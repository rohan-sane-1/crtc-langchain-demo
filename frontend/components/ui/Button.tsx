import type { ComponentProps } from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost";
export type ButtonSize = "md" | "sm";

const base =
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-sm font-medium transition-colors duration-120 ease-standard";

const sizes: Record<ButtonSize, string> = {
  md: "h-9 px-4 text-ui",
  sm: "h-8 px-3 text-meta",
};

const variants: Record<ButtonVariant, string> = {
  primary: "bg-accent text-white hover:bg-accent-strong active:bg-accent-strong",
  secondary: "border border-line-strong bg-canvas text-ink hover:bg-hover active:bg-pressed",
  ghost: "text-ink-2 hover:bg-hover hover:text-ink active:bg-pressed",
};

const disabled: Record<ButtonVariant, string> = {
  primary: "disabled:cursor-not-allowed disabled:border disabled:border-line disabled:bg-sunken disabled:text-ink-3",
  secondary: "disabled:cursor-not-allowed disabled:border-line disabled:bg-sunken disabled:text-ink-3",
  ghost: "disabled:cursor-not-allowed disabled:bg-transparent disabled:text-ink-4",
};

/** Class string so links and labels can look like buttons. */
export function buttonClass(variant: ButtonVariant = "secondary", size: ButtonSize = "md", extra = "") {
  return `${base} ${sizes[size]} ${variants[variant]} ${disabled[variant]} ${extra}`.trim();
}

export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  type = "button",
  ...rest
}: ComponentProps<"button"> & { variant?: ButtonVariant; size?: ButtonSize }) {
  return <button type={type} className={buttonClass(variant, size, className)} {...rest} />;
}

export function IconButton({
  className = "",
  type = "button",
  ...rest
}: ComponentProps<"button"> & { "aria-label": string }) {
  return (
    <button
      type={type}
      className={`inline-flex size-10 shrink-0 items-center justify-center rounded-sm text-ink-2 transition-colors duration-120 ease-standard hover:bg-hover hover:text-ink active:bg-pressed disabled:cursor-not-allowed disabled:bg-transparent disabled:text-ink-4 md:size-8 ${className}`}
      {...rest}
    />
  );
}
