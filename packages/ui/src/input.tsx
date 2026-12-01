import type { InputHTMLAttributes, TextareaHTMLAttributes } from "react";
import { cn } from "./cn.js";

export type InputProps = InputHTMLAttributes<HTMLInputElement>;

export function Input({ className, type = "text", ...props }: InputProps) {
  return (
    <input
      type={type}
      className={cn(
        "flex h-9 w-full rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-3 py-1.5 text-sm text-[var(--ivy-text-primary)] placeholder:text-[var(--ivy-text-muted)] transition-colors hover:border-[var(--ivy-border-strong)] disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export type TextareaProps = TextareaHTMLAttributes<HTMLTextAreaElement>;

export function Textarea({ className, ...props }: TextareaProps) {
  return (
    <textarea
      className={cn(
        "flex min-h-[44px] w-full resize-none rounded-xl border border-[var(--ivy-border)] bg-[var(--ivy-surface)] px-3.5 py-2.5 text-sm text-[var(--ivy-text-primary)] placeholder:text-[var(--ivy-text-muted)] transition-colors hover:border-[var(--ivy-border-strong)] disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
