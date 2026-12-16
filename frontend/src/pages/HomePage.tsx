import { Link } from "react-router-dom";

import { DebugPanel } from "@/components/DebugPanel";
import { OptionsPanel } from "@/components/OptionsPanel";
import { ServicesNotice } from "@/components/ServicesNotice";
import { StatusBanner } from "@/components/StatusBanner";
import { UrlForm } from "@/components/UrlForm";
import { useDownloader } from "@/hooks/useDownloader";
import { useSettings } from "@/lib/settings";

/** Tela inicial: mascote e URL no centro; opções aparecem logo abaixo sem deslocar o topo. */
export function HomePage() {
  const d = useDownloader();
  const settings = useSettings();

  return (
    <div className="flex min-h-full w-full flex-col items-center justify-between">
      <ServicesNotice />

      <div className="flex w-full max-w-[640px] flex-col items-center pt-[2vh] pb-6 max-md:pt-[7vh]">
        <div className="flex w-full flex-col items-center gap-[15px]">
          <div
            id="octora-mascot"
            className="flex items-center justify-center select-none"
          >
            <img
              src="/octora/octora-black.svg"
              alt="octora"
              draggable={false}
              className="block h-[clamp(115px,22vh,190px)] w-auto object-contain dark:hidden"
            />
            <img
              src="/octora/octora-white.svg"
              alt="octora"
              draggable={false}
              className="hidden h-[clamp(115px,22vh,190px)] w-auto object-contain dark:block"
            />
          </div>

          <UrlForm
            url={d.url}
            hint={d.urlHint}
            busy={d.busy}
            onChange={d.onUrlChange}
            onSubmit={() => void d.analyze()}
            onPasteButton={() => void d.pasteFromClipboard()}
            onClear={d.resetAll}
            onAutoAnalyze={(value) => void d.analyze(value)}
          />
        </div>

        <div className="mt-3 flex w-full flex-col gap-3">
          <StatusBanner status={d.status} debug={settings.debug} />
          <OptionsPanel d={d} />
          {settings.debug && <DebugPanel state={d.debug.state} />}
        </div>
      </div>

      <footer
        id="terms-note"
        className="pb-1.5 text-center text-xs font-medium text-muted-foreground max-md:pb-0 max-md:text-[11px]"
      >
        Ao continuar, você concorda com os{" "}
        <Link
          to="/settings/terms"
          className="underline underline-offset-[3px] hover:text-foreground"
        >
          Termos e Ética de Uso
        </Link>
      </footer>
    </div>
  );
}
