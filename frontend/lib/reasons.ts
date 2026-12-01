// What each machine-readable reason means for the person reading it.
export const REASONS: Record<string, string> = {
  robots_disallowed:
    "The site's robots.txt asks automated tools not to download this. It is listed here but its content is not searchable.",
  cloudflare_challenge:
    "The site's bot protection refused an automated request. It is not retried; the content is not searchable.",
  http_403: "The server refused the request (HTTP 403).",
  http_401: "The server requires a login (HTTP 401).",
  rate_limited_429: "The server asked us to slow down (HTTP 429); it will be tried again later.",
  needs_ocr: "A scanned document with no text layer. OCR is not supported yet.",
  unsupported_type: "A file type that is not read.",
  nested_archive: "An archive inside an archive; never opened for safety.",
  duplicate_format: "Same filing as a PDF that is already included.",
  type_mismatch: "The file's contents did not match its claimed type, so it was not read.",
  unsafe_archive: "The ZIP file looked unsafe (path traversal, link, or decompression bomb) and was refused.",
  fetch_failed: "A temporary download problem; it will be retried on the next sync.",
  not_found: "The file no longer exists on the site.",
  encrypted: "Password-protected.",
  malformed: "The file is corrupt or could not be read.",
  timeout: "Reading the file took too long.",
  crashed: "The file reader crashed on this file.",
  internal_error: "An unexpected error; the other documents were not affected.",
};
