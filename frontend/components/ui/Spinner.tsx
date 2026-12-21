export function Spinner({ className = "" }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-block size-3.5 animate-[spin_700ms_linear_infinite] rounded-full border-2 border-current border-t-transparent text-ink-3 ${className}`}
    />
  );
}
