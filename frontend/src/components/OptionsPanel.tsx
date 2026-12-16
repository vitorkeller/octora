import { Segmented } from "@/components/Segmented";
import { SwitchRow } from "@/components/SwitchRow";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { Downloader } from "@/hooks/useDownloader";
import { languageLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

const DEFAULT_TIER_HINT = "Se a qualidade escolhida não existir, o app usa a mais próxima abaixo.";

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-xs font-medium text-muted-foreground">{title}</div>
      {children}
    </div>
  );
}

/** Opções de download compactas e minimalistas: aparecem abaixo do campo após a análise. */
export function OptionsPanel({ d }: { d: Downloader }) {
  const a = d.analysis;
  if (!a) return null;

  const imagesHint =
    a.images > 0
      ? `${a.images} ${a.images === 1 ? "imagem encontrada" : "imagens encontradas"} nesta página (arquivos separados dos vídeos; ícones, logos e capas são ignorados).`
      : "";

  return (
    <section
      id="options"
      aria-label="Opções de download"
      className="flex flex-col gap-3.5 rounded-[11px] border border-border bg-card/70 p-4 animate-in fade-in-0 slide-in-from-bottom-1"
    >
      <div className="flex flex-col gap-1.5 border-b border-border/70 pb-3">
        <div id="mediaTitle" className="text-[13.5px] leading-snug font-medium [overflow-wrap:anywhere]">
          {a.title || "Mídia encontrada"}
        </div>
        <div className="flex flex-wrap gap-1.5" id="foundChips">
          {a.videos > 0 && <Badge variant="ok">{`${a.videos} ${a.videos === 1 ? "vídeo" : "vídeos"}`}</Badge>}
          {a.duplicates > 0 && <Badge>{`${a.duplicates} ${a.duplicates === 1 ? "repetido ignorado" : "repetidos ignorados"}`}</Badge>}
          {a.images > 0 && <Badge>{`${a.images} ${a.images === 1 ? "imagem" : "imagens"}`}</Badge>}
          {a.subtitles.length > 0 && <Badge>legendas</Badge>}
        </div>
      </div>

      <Group title="Vídeo">
        <Segmented
          id="tierList"
          aria-label="Qualidade do vídeo"
          value={d.tier}
          onValueChange={d.setTier}
          className="grid grid-cols-3 sm:grid-cols-9"
        >
          {a.tiers.map((t) => (
            <RadioGroupItem
              key={t.label}
              value={t.label}
              disabled={!t.available}
              title={!t.available ? "Indisponível para esta mídia" : t.exact ? "Disponível" : "Sem formato exato: usa o mais próximo abaixo"}
              className="h-7 text-xs font-mono"
            >
              {t.label}
            </RadioGroupItem>
          ))}
        </Segmented>
        <p id="tierHint" className="text-[11.5px] leading-normal text-muted-foreground">
          {a.videos > 1 ? `${a.videos} vídeos encontrados: a qualidade escolhida vale para todos. ${DEFAULT_TIER_HINT}` : DEFAULT_TIER_HINT}
        </p>
      </Group>

      <Group title="Áudio">
        <Segmented
          id="audioChoice"
          aria-label="Áudio do vídeo"
          value={d.audio}
          onValueChange={(v) => d.setAudio(v as "with" | "mute")}
          className="grid grid-cols-2 max-sm:grid-cols-1"
        >
          <RadioGroupItem value="with" className="h-8 justify-center text-xs">
            Com áudio
          </RadioGroupItem>
          <RadioGroupItem value="mute" className="h-8 justify-center text-xs">
            Mudo (sem áudio)
          </RadioGroupItem>
        </Segmented>
      </Group>

      {a.subtitles.length > 0 && (
        <Group title="Legendas">
          <div className="flex flex-col gap-2.5">
            <SwitchRow
              id="subsToggle"
              label="Baixar legenda"
              hint="Baixa a legenda como arquivo .srt separado, junto do vídeo."
              checked={d.subsOn}
              onCheckedChange={d.setSubsOn}
            />
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="subsLang" className="text-xs text-muted-foreground">
                Idioma
              </Label>
              <Select value={d.subsLang} onValueChange={d.setSubsLang} disabled={!d.subsOn}>
                <SelectTrigger id="subsLang" aria-label="Idioma da legenda" className={cn("h-8 min-w-44 text-xs")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {a.subtitles.map((s) => (
                    <SelectItem key={s.lang} value={s.lang} className="text-xs">
                      {languageLabel(s.lang, s.auto)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        </Group>
      )}

      {a.images > 0 && (
        <Group title="Imagens">
          <SwitchRow
            id="imagesToggle"
            label="Baixar também as imagens da página"
            hint={imagesHint}
            checked={d.imagesOn}
            onCheckedChange={d.setImagesOn}
          />
        </Group>
      )}

      <Button
        id="downloadBtn"
        type="button"
        className="mt-0.5 h-10 w-full rounded-[11px] text-[13.5px] font-medium"
        disabled={d.busy}
        onClick={() => void d.download()}
      >
        {d.downloadLabel}
      </Button>
    </section>
  );
}
