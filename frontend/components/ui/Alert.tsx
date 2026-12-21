import type { HTMLAttributes, ReactNode } from "react";
import { AlertCircleIcon, AlertTriangleIcon } from "./icons";

export type AlertTone = "danger" | "warning" | "neutral";

const tones: Record<AlertTone, string> = {
  danger: "border-danger-line bg-danger-bg text-danger",
  warning: "border-warning-line bg-warning-bg text-warning",
  neutral: "border-line bg-sunken text-ink-2",
};

/** Keeps whatever role / aria attributes the caller passes. Body text is the caller's element or string. */
export function Alert({
  tone,
  title,
  compact = false,
  className = "",
  children,
  ...rest
}: {
  tone: AlertTone;
  title?: string;
  compact?: boolean;
  children: ReactNode;
} & HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={`flex items-start gap-2 rounded-md border ${compact ? "px-3 py-2" : "p-3"} ${tones[tone]} ${className}`}
      {...rest}
    >
      <span className="mt-0.5 shrink-0">
        {tone === "danger" ? <AlertCircleIcon /> : tone === "warning" ? <AlertTriangleIcon /> : <AlertCircleIcon />}
      </span>
      <div className="min-w-0 text-meta">
        {title ? <p className="font-medium">{title}</p> : null}
        {children}
      </div>
    </div>
  );
}
