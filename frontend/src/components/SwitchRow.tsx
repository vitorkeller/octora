import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

interface Props {
  id: string;
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onCheckedChange: (checked: boolean) => void;
}

/** Linha "texto + interruptor" usada nas opções e nas configurações. */
export function SwitchRow({ id, label, hint, checked, disabled, onCheckedChange }: Props) {
  return (
    <div className="flex items-center justify-between gap-4">
      <Label htmlFor={id} className="flex-1 cursor-pointer flex-col items-start gap-0.5 leading-snug">
        <span>{label}</span>
        {hint && <span className="text-xs font-normal text-muted-foreground">{hint}</span>}
      </Label>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onCheckedChange} />
    </div>
  );
}
