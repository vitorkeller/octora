import type * as React from "react";

import { RadioGroup } from "@/components/ui/radio-group";
import { cn } from "@/lib/utils";

/** Grupo de rádios no estilo "segmented" (opções lado a lado ou empilhadas). */
export function Segmented({ className, ...props }: React.ComponentProps<typeof RadioGroup>) {
  return <RadioGroup className={cn("flex w-full gap-1 rounded-lg border bg-secondary p-1", className)} {...props} />;
}
