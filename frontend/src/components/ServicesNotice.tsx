import { useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";

import { cn } from "@/lib/utils";

/** Aviso de "Serviços Suportados" no topo da tela inicial: botão limpo e popover flutuante (não empurra o layout). */
export function ServicesNotice() {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  return (
    <div
      id="supported-services"
      ref={rootRef}
      className="relative z-20 flex h-[35px] max-w-[400px] flex-col items-center"
    >
      <button
        id="services-button"
        type="button"
        aria-expanded={open}
        aria-controls="servicesPanel"
        onClick={() => setOpen((prev) => !prev)}
        className={cn(
          "group flex h-[35px] cursor-pointer items-center justify-start gap-[9px] rounded-[18px] border-0 bg-transparent py-[7px] pr-[13px] pl-[10px] text-[13px] font-medium text-foreground transition-colors select-none",
          "hover:bg-foreground/[0.06] active:bg-foreground/[0.09]",
        )}
      >
        <span
          className={cn(
            "grid size-[22px] flex-none place-items-center rounded-full bg-muted transition-[background-color,transform] duration-200",
            "group-hover:bg-accent",
            open && "rotate-45",
          )}
        >
          <Plus className="size-[16px] stroke-[2.2] text-foreground" />
        </span>
        <span>Serviços Suportados</span>
      </button>

      {open && (
        <div
          id="servicesPanel"
          role="dialog"
          aria-label="Serviços Suportados"
          className="absolute top-[calc(100%+6px)] left-1/2 z-30 flex w-[min(400px,calc(100vw-2rem))] -translate-x-1/2 flex-col gap-2.5 rounded-[14px] border border-border bg-card p-4 text-[13px] leading-relaxed text-foreground shadow-xl animate-in fade-in-0 zoom-in-95 duration-150"
        >
          <p>
            O Octora aceita todos os sites possíveis: ele usa o yt-dlp, que
            reconhece mais de mil serviços, e ainda inspeciona a página em busca
            de vídeos, manifestos e imagens quando nenhum serviço é reconhecido.
            Se algum link não for suportado no momento, o sistema poderá ser
            atualizado futuramente.
          </p>
        </div>
      )}
    </div>
  );
}
