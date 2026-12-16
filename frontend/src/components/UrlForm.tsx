import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Clipboard,
  Link as LinkIcon,
  Loader2,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { normalizeUrl } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Props {
  url: string;
  hint: string;
  busy: boolean;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onPasteButton: () => void;
  onClear: () => void;
  onAutoAnalyze: (value: string) => void;
}

export function UrlForm({
  url,
  hint,
  busy,
  onChange,
  onSubmit,
  onPasteButton,
  onClear,
  onAutoAnalyze,
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [focused, setFocused] = useState(false);

  const isDownloadable = Boolean(normalizeUrl(url));
  const clearVisible = Boolean(url && !busy);
  const hasRightAction = clearVisible || isDownloadable || !url;

  useEffect(() => {
    const handleKeydown = (e: KeyboardEvent) => {
      if (!inputRef.current || busy) return;

      if (
        ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") ||
        (e.key === "/" && document.activeElement !== inputRef.current)
      ) {
        e.preventDefault();
        inputRef.current.focus();
      }

      if (
        e.key === "Escape" &&
        document.activeElement === inputRef.current &&
        url
      ) {
        onClear();
      }
    };

    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [busy, url, onClear]);

  return (
    <form
      id="urlForm"
      noValidate
      autoComplete="off"
      className="relative flex w-full max-w-[640px] flex-col gap-[6px]"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <div
        id="urlField"
        className={cn(
          "flex min-h-[44px] items-center gap-[8px] rounded-[10px] border-[2px] border-input bg-transparent py-[3px] pr-[10px] pl-[10px] transition-[border-color,box-shadow]",
          focused
            ? "border-foreground ring-1 ring-foreground"
            : "hover:border-foreground/40",
          hasRightAction && "pr-[3px]",
        )}
      >
        {busy ? (
          <Loader2 className="size-[18px] flex-none animate-spin text-foreground" />
        ) : (
          <LinkIcon
            className={cn(
              "size-[18px] flex-none transition-colors",
              focused || isDownloadable
                ? "text-foreground"
                : "text-muted-foreground",
            )}
          />
        )}

        <Input
          ref={inputRef}
          id="urlInput"
          type="text"
          inputMode="url"
          spellCheck={false}
          autoCapitalize="off"
          maxLength={512}
          placeholder="Cole o link aqui"
          aria-label="Link da página ou do vídeo"
          value={url}
          readOnly={busy}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onChange={(e) => onChange(e.target.value)}
          onPaste={() => {
            setTimeout(() => {
              const value = inputRef.current?.value ?? "";
              if (normalizeUrl(value)) onAutoAnalyze(value);
            }, 0);
          }}
          className="h-[38px] min-w-0 flex-1 rounded-[11px] border-0 bg-transparent px-0 py-[10px] font-mono text-[14px] font-medium shadow-none placeholder:text-muted-foreground focus-visible:ring-0"
        />

        {!url && (
          <button
            id="pasteBtn"
            type="button"
            disabled={busy}
            onClick={onPasteButton}
            className={cn(
              "inline-flex h-8 flex-none cursor-pointer items-center justify-center gap-[6px] rounded-[8px] border border-input bg-secondary px-[11px] text-[13px] font-medium text-secondary-foreground transition-[background-color,border-color,color] select-none",
              "hover:border-foreground/40 hover:bg-accent active:bg-accent/80 disabled:pointer-events-none disabled:opacity-50",
            )}
          >
            <Clipboard className="size-[15px] stroke-[1.9]" />
            <span>Colar</span>
          </button>
        )}

        {clearVisible && (
          <Button
            id="clearBtn"
            type="button"
            variant="ghost"
            size="icon"
            className="size-8 flex-none rounded-[8px] text-muted-foreground hover:text-foreground"
            aria-label="Limpar link e resultado"
            disabled={busy}
            onClick={onClear}
          >
            <X className="size-4" />
          </Button>
        )}

        {isDownloadable && (
          <Button
            id="analyzeBtn"
            type="submit"
            size="icon"
            className="size-8 flex-none rounded-[8px]"
            aria-label="Analisar link"
            title="Analisar link"
            disabled={busy}
          >
            <ArrowRight className="size-4" />
          </Button>
        )}
      </div>

      {hint && (
        <div
          id="action-container"
          className="flex items-center justify-between gap-3"
        >
          <p id="urlHint" className="text-xs font-medium text-muted-foreground">
            {hint}
          </p>
        </div>
      )}
    </form>
  );
}
