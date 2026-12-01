import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Button, type ButtonProps } from "./button.js";
import { Tooltip, TooltipContent, TooltipTrigger } from "./tooltip.js";

export interface IconButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children">, Pick<ButtonProps, "variant"> {
  label: string;
  icon: ReactNode;
  tooltip?: string;
  size?: "sm" | "md" | "lg";
}

const SIZE_MAP = {
  sm: "h-8 w-8",
  md: "h-9 w-9",
  lg: "h-10 w-10",
} as const;

export function IconButton({
  label,
  icon,
  tooltip,
  variant = "ghost",
  size = "md",
  className,
  ...props
}: IconButtonProps) {
  const btn = (
    <Button
      type="button"
      variant={variant}
      size="icon"
      aria-label={label}
      className={`${SIZE_MAP[size]} ${className ?? ""}`.trim()}
      {...props}
    >
      {icon}
    </Button>
  );

  if (!tooltip) {
    return btn;
  }

  return (
    <Tooltip>
      <TooltipTrigger asChild>{btn}</TooltipTrigger>
      <TooltipContent>{tooltip}</TooltipContent>
    </Tooltip>
  );
}
