"use client";

import { useId } from "react";
import { buttonClass } from "@/components/ui/Button";
import { UploadIcon } from "@/components/ui/icons";
import { Spinner } from "@/components/ui/Spinner";
import type { DocItem } from "@/lib/api";
import { UPLOAD_ACCEPT, type CaseSync } from "@/lib/use-case-sync";

/** "Add file" for one missing document: the file fills exactly that document, no name matching.
 * A label around a hidden input, so it opens the file picker from a real click. */
export function AddFileButton({
  doc,
  sync,
  disabled,
  className = "",
}: {
  doc: DocItem;
  sync: CaseSync;
  disabled: boolean;
  className?: string;
}) {
  const id = useId();
  const busyHere = sync.uploadProgress?.targetId === doc.id;
  const off = disabled || sync.uploading;
  const title = doc.title ?? "Untitled";
  return (
    <label
      htmlFor={id}
      className={`${buttonClass("secondary", "sm", className)} shrink-0 focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
        off ? "cursor-not-allowed !border-line !bg-sunken !text-ink-3" : "cursor-pointer"
      }`}
    >
      {busyHere ? <Spinner /> : <UploadIcon size={14} />}
      {busyHere ? "Adding…" : "Add file"}
      <input
        id={id}
        type="file"
        className="sr-only"
        accept={UPLOAD_ACCEPT}
        disabled={off}
        aria-label={`Add the saved file for ${title}`}
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void sync.upload([f], { id: doc.id, title });
        }}
      />
    </label>
  );
}
