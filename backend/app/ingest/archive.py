"""Safe ZIP handling. We never extract to disk by member name and never trust declared sizes.

Archive-level rejections (``UnsafeArchive``; the whole ZIP is refused, nothing is processed):
  * not a ZIP / corrupt central directory
  * more than ``max_entries`` entries, or more than ``max_total_entries`` across all nesting levels
    sharing one ``ReadBudget`` (``too_many_entries_total``)
  * zip-slip: absolute path, drive letter, backslash tricks, ``..`` segments, NUL bytes
  * symlink entries (Unix mode bits in the external attributes)
  * declared total uncompressed size over the cap, or an implausible compression ratio

Member-level outcomes (the member is handled alone; the others are still processed):
  * ``Entry.skip_reason``: ``os_junk`` (metadata files), ``password_protected``,
    ``member_too_large`` (declared size over the per-member cap)
  * ``read()`` raises ``MemberError``: ``corrupt_member`` (bad CRC, truncated, unsupported method)
    or ``unsafe_member`` (really inflates past the size/ratio cap; declared sizes lie)

Nesting is decided by the caller (the pipeline); this module only opens one level. The read budget
can be shared between levels so a ZIP-in-a-ZIP cannot multiply the allowance.

Member names are only ever used as display text (after normalisation); a stored file's name is
always its SHA-256.
"""

import io
import stat
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Self

MIN_RATIO_SIZE = 64 * 1024  # ratio is meaningless for tiny files (100 zero bytes compress 100:1)
READ_CHUNK = 64 * 1024
JUNK_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})


class UnsafeArchive(Exception):
    """The archive as a whole must be refused. `reason` is a stable code."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


class MemberError(Exception):
    """One member could not be read. `code` is ``corrupt_member`` or ``unsafe_member``."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _default_total_entries() -> int:
    from app.config import get_settings  # late: keeps this module importable without settings

    return get_settings().kb_max_zip_total_entries


@dataclass(frozen=True)
class ArchiveLimits:
    max_entries: int = 500
    max_total_bytes: int = 300 * 1024 * 1024
    max_member_bytes: int = 50 * 1024 * 1024
    max_ratio: float = 100.0
    # entries across ALL nesting levels of one top-level archive / one upload (security review H2)
    max_total_entries: int = field(default_factory=_default_total_entries)


@dataclass
class ReadBudget:
    """Bytes actually inflated and entries listed so far; share one instance across nested
    archive levels so a ZIP-in-a-ZIP cannot multiply the allowance."""

    read_total: int = 0
    entries: int = 0


@dataclass(frozen=True)
class Entry:
    index: int
    name: str  # decoded, display only; may contain odd characters
    size: int  # declared uncompressed size
    compressed: int
    crc: int
    skip_reason: str | None = None  # set => member must not be processed
    dup_index: int = 1  # 1 for the first entry with this name, 2, 3... for repeats


def decode_name(filename: str, flag_bits: int) -> str:
    """Member name as the author meant it. Without the UTF-8 flag, zipfile decodes as cp437;
    real archives from Windows tools hold UTF-8 or cp1252 bytes there."""
    if flag_bits & 0x800:
        return filename
    try:
        raw = filename.encode("cp437")
    except UnicodeEncodeError:
        return filename
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


MAX_NAME_CHARS = 1000


def clean_display_name(name: str) -> str:
    """Drop control/format characters (newlines, bidi overrides such as U+202E) and cap the length,
    so a member name cannot spoof an extension in the UI or forge log lines (review L4)."""
    cleaned = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf"))
    return cleaned[:MAX_NAME_CHARS]


def _bad_name(name: str) -> bool:
    if "\x00" in name:
        return True
    unified = name.replace("\\", "/")
    if unified.startswith("/") or (len(unified) > 1 and unified[1] == ":"):
        return True
    return any(part == ".." for part in unified.split("/"))


def is_junk(name: str) -> bool:
    unified = name.replace("\\", "/")
    base = unified.rsplit("/", 1)[-1]
    return (
        unified.startswith("__MACOSX/")
        or base.startswith("._")
        or base.lower() in JUNK_NAMES
    )


class SafeZip:
    """Validated, read-only view of a ZIP held in memory."""

    def __init__(
        self, data: bytes, limits: ArchiveLimits | None = None, budget: ReadBudget | None = None
    ) -> None:
        self.limits = limits or ArchiveLimits()
        self.budget = budget or ReadBudget()
        try:
            self._zf = zipfile.ZipFile(io.BytesIO(data))
            infos = self._zf.infolist()
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, EOFError) as e:
            raise UnsafeArchive("bad_zip", type(e).__name__) from e
        if len(infos) > self.limits.max_entries:
            raise UnsafeArchive("too_many_entries", f"{len(infos)} > {self.limits.max_entries}")
        if self.budget.entries + len(infos) > self.limits.max_total_entries:
            raise UnsafeArchive(
                "too_many_entries_total",
                f"{self.budget.entries + len(infos)} > {self.limits.max_total_entries}",
            )
        self.budget.entries += len(infos)

        declared_total = 0
        entries: list[Entry] = []
        seen_names: dict[str, int] = {}
        for i, info in enumerate(infos):
            name = decode_name(info.filename, info.flag_bits)
            if _bad_name(info.filename) or _bad_name(name):
                raise UnsafeArchive("path_traversal", "unsafe member path")
            name = clean_display_name(name)
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and (stat.S_ISLNK(mode) or stat.S_ISCHR(mode) or stat.S_ISBLK(mode)):
                raise UnsafeArchive("symlink", "link or device entry")
            declared_total += info.file_size
            if declared_total > self.limits.max_total_bytes:
                raise UnsafeArchive("too_large_uncompressed", f"> {self.limits.max_total_bytes}")
            if (
                info.file_size > MIN_RATIO_SIZE
                and info.file_size / max(info.compress_size, 1) > self.limits.max_ratio
            ):
                raise UnsafeArchive("zip_bomb", "compression ratio too high")
            skip = None
            if is_junk(name):
                skip = "os_junk"
            elif info.flag_bits & 0x1:
                skip = "password_protected"
            elif info.file_size > self.limits.max_member_bytes:
                skip = "member_too_large"
            seen_names[name] = seen_names.get(name, 0) + 1
            entries.append(
                Entry(
                    i, name, info.file_size, info.compress_size, info.CRC, skip, seen_names[name]
                )
            )
        self.entries = entries
        # every file entry, OS junk included: the report reconciles child rows against this
        self.expected_members = len(entries)

    def read(self, entry: Entry) -> bytes:
        """Return the member's bytes, enforcing the real (not declared) size/ratio limits."""
        info = self._zf.infolist()[entry.index]
        cap = min(self.limits.max_member_bytes, self.limits.max_total_bytes - self.budget.read_total)
        out = bytearray()
        try:
            with self._zf.open(info) as f:
                while True:
                    chunk = f.read(READ_CHUNK)
                    if not chunk:
                        break
                    out += chunk
                    if len(out) > cap:
                        raise MemberError("unsafe_member", "member inflates past the size cap")
                    if (
                        len(out) > MIN_RATIO_SIZE
                        and len(out) / max(info.compress_size, 1) > self.limits.max_ratio
                    ):
                        raise MemberError("unsafe_member", "member compression ratio too high")
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, EOFError) as e:
            # CRC mismatch, truncated data, unsupported compression method, bad password flag...
            raise MemberError("corrupt_member", type(e).__name__) from e
        self.budget.read_total += len(out)
        return bytes(out)

    def close(self) -> None:
        self._zf.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
