import type { Status } from "@/hooks/useDownloader";
import { cn } from "@/lib/utils";

/** Mensagem de status; a dica para ativar o modo debug só aparece com o modo debug desligado. */
export function StatusBanner({
  status,
  debug,
}: {
  status: Status;
  debug: boolean;
}) {
  return (
    <div role="status" aria-live="polite" id="statusBanner">
      {status.text && (
        <div
          className={cn(
            "rounded-[10px] border bg-card px-3.5 py-2.5 text-[13.5px]",
            status.level === "ok" && "border-ok",
            status.level === "error" && "border-destructive",
          )}
        >
          {status.text}
          {status.hint && !debug && (
            <span className="mt-0.5 block text-[12.5px] text-muted-foreground">
              {status.hint}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
