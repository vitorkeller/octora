import * as React from "react";
import * as RadioGroupPrimitive from "@radix-ui/react-radio-group";

import { cn } from "@/lib/utils";

function RadioGroup({
  className,
  ...props
}: React.ComponentProps<typeof RadioGroupPrimitive.Root>) {
  return (
    <RadioGroupPrimitive.Root
      data-slot="radio-group"
      className={cn("grid gap-2", className)}
      {...props}
    />
  );
}

/** Item no estilo "segmented" do octora: botão-rádio acessível (setas do teclado, foco visível). */
function RadioGroupItem({
  className,
  ...props
}: React.ComponentProps<typeof RadioGroupPrimitive.Item>) {
  return (
    <RadioGroupPrimitive.Item
      data-slot="radio-group-item"
      className={cn(
        "flex min-h-9 flex-1 cursor-pointer items-center justify-center rounded-md px-3 py-2 text-sm font-semibold text-muted-foreground transition-colors outline-none",
        "hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50",
        "data-[state=checked]:bg-primary data-[state=checked]:text-primary-foreground",
        "disabled:cursor-not-allowed disabled:line-through disabled:opacity-40 disabled:hover:text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

export { RadioGroup, RadioGroupItem };
