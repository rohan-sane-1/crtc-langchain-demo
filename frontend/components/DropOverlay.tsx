/** Full-panel overlay while files are dragged over the documents panel. */
export function DropOverlay({
  visible,
  locked,
  adding,
  notice,
}: {
  visible: boolean;
  locked: boolean;
  /** Files are being added right now (a kind of lock with its own words). */
  adding: boolean;
  notice: string;
}) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none fixed inset-y-2 right-2 z-[51] flex w-[calc(100%-16px)] flex-col items-center justify-center gap-1 rounded-md border-2 bg-canvas/95 px-6 text-center motion-safe:transition-opacity duration-120 sm:w-[384px] xl:w-[344px] ${
        locked ? "border-line-strong" : "border-ink"
      } ${visible ? "opacity-100" : "opacity-0"}`}
    >
      {locked ? (
        <p className="text-ui font-semibold text-ink">
          {adding
            ? "Copilot is still adding your last files. Drop these when it finishes."
            : "You can add files when the sync finishes."}
        </p>
      ) : (
        <>
          <p className="text-ui font-semibold text-ink">Drop to add to {notice}</p>
          <p className="text-caption text-ink-3">ZIP, PDF, Word, Excel, PowerPoint, HTML, text or images</p>
        </>
      )}
    </div>
  );
}
