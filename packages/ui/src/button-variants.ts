import { cva } from "class-variance-authority";

export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-45 cursor-pointer",
  {
    variants: {
      variant: {
        primary:
          "bg-[var(--ivy-accent)] text-[var(--ivy-accent-fg)] hover:bg-[var(--ivy-accent-hover)] shadow-sm",
        secondary:
          "border border-[var(--ivy-border)] bg-[var(--ivy-surface-elevated)] text-[var(--ivy-text-primary)] hover:bg-[var(--ivy-surface-subtle)]",
        outline:
          "border border-[var(--ivy-border-strong)] bg-transparent text-[var(--ivy-text-primary)] hover:bg-[var(--ivy-surface-subtle)]",
        ghost:
          "bg-transparent text-[var(--ivy-text-secondary)] hover:bg-[var(--ivy-surface-subtle)] hover:text-[var(--ivy-text-primary)]",
        danger:
          "border border-[color-mix(in_srgb,var(--ivy-danger)_35%,transparent)] bg-[var(--ivy-danger-soft)] text-[var(--ivy-danger)] hover:opacity-90",
      },
      size: {
        sm: "h-8 px-3 text-xs",
        md: "h-9 px-4 text-sm",
        lg: "h-11 px-5 text-sm",
        icon: "h-9 w-9 p-0",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "md",
    },
  },
);
