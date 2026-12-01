import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import type { ComponentPropsWithoutRef } from "react";
import { cn } from "./cn.js";

export const TooltipProvider = TooltipPrimitive.Provider;
export const Tooltip = TooltipPrimitive.Root;
export const TooltipTrigger = TooltipPrimitive.Trigger;

export function TooltipContent({
  className,
  sideOffset = 6,
  ...props
}: ComponentPropsWithoutRef<typeof TooltipPrimitive.Content>) {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Content
        sideOffset={sideOffset}
        className={cn(
          "z-50 rounded-lg border border-[var(--ivy-border-strong)] bg-[var(--ivy-surface-elevated)] px-2.5 py-1.5 text-xs font-medium text-[var(--ivy-text-primary)] shadow-[var(--ivy-shadow-soft)]",
          className,
        )}
        {...props}
      />
    </TooltipPrimitive.Portal>
  );
}
