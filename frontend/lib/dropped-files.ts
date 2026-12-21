/** Files from a drop, including the contents of dropped folders (walked recursively).
 *
 * `dataTransfer.files` lists a dropped folder as a single empty entry, so folders are read through
 * the entry API instead. Entries must be taken synchronously inside the drop handler (the
 * DataTransfer is emptied once the handler returns), which is why this is split into a sync
 * `collect` and an async read. Hidden files (".DS_Store", "desktop.ini" lookalikes) are skipped. */

const MAX_FILES = 2000; // a runaway folder must not queue thousands of uploads

function isHidden(name: string): boolean {
  return name.startsWith(".") || name.toLowerCase() === "desktop.ini" || name.toLowerCase() === "thumbs.db";
}

function fileOf(entry: FileSystemFileEntry): Promise<File | null> {
  return new Promise((resolve) => entry.file(resolve, () => resolve(null)));
}

function readBatch(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  return new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
}

async function walk(entry: FileSystemEntry, out: File[]): Promise<void> {
  if (out.length >= MAX_FILES || isHidden(entry.name)) return;
  if (entry.isFile) {
    const f = await fileOf(entry as FileSystemFileEntry);
    if (f) out.push(f);
    return;
  }
  if (entry.isDirectory) {
    const reader = (entry as FileSystemDirectoryEntry).createReader();
    // readEntries returns at most ~100 entries per call: keep reading until it returns none.
    for (let batch = await readBatch(reader); batch.length; batch = await readBatch(reader)) {
      for (const child of batch) await walk(child, out);
    }
  }
}

/** Call synchronously in the drop handler; await the result afterwards. */
export function droppedFiles(dt: DataTransfer): Promise<File[]> {
  const entries = Array.from(dt.items)
    .filter((i) => i.kind === "file")
    .map((i) => i.webkitGetAsEntry?.() ?? null);
  if (!entries.length || entries.some((e) => e === null)) {
    return Promise.resolve(Array.from(dt.files)); // no entry API: plain files only
  }
  return (async () => {
    const out: File[] = [];
    for (const e of entries) await walk(e as FileSystemEntry, out);
    return out;
  })();
}
