import { useEffect, useState } from "react";
import {
  ExternalLink,
  FileText,
  Info,
  Lock,
  SlidersHorizontal,
  Sun,
  Users,
  type LucideIcon,
} from "lucide-react";
import { Link, NavLink, useParams } from "react-router-dom";

import { Segmented } from "@/components/Segmented";
import { SwitchRow } from "@/components/SwitchRow";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroupItem } from "@/components/ui/radio-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { resetSettings, updateSettings, useSettings } from "@/lib/settings";
import type { FilenameStyle, ImpersonateClient, Theme } from "@/lib/types";
import { cn } from "@/lib/utils";
import { NotFoundPage } from "./NotFoundPage";

export const SETTINGS_TABS: {
  slug: string;
  label: string;
  icon: LucideIcon;
  color: string;
}[] = [
  { slug: "appearance", label: "Aparência", icon: Sun, color: "bg-[#2f6df0]" },
  { slug: "privacy", label: "Privacidade", icon: Lock, color: "bg-[#5b5bf0]" },
  {
    slug: "advanced",
    label: "Avançado",
    icon: SlidersHorizontal,
    color: "bg-[#6b6b6b]",
  },
  { slug: "general", label: "Geral", icon: Info, color: "bg-[#1e9b5a]" },
  { slug: "terms", label: "Termos", icon: FileText, color: "bg-[#d28a12]" },
  {
    slug: "credits",
    label: "Créditos e Comunidade",
    icon: Users,
    color: "bg-[#e0457b]",
  },
];

const NAME_EXAMPLES: Record<FilenameStyle, string> = {
  classic: "Título do vídeo.mp4",
  basic: "Título do vídeo - Autor.mp4",
  pretty: "Título do vídeo - Autor (1080p, h264, site).mp4",
};

function Panel({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <section id={`panel-${id}`} className="flex max-w-[600px] flex-col gap-4">
      {children}
    </section>
  );
}

function H3({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="mt-4 text-[15px] font-semibold tracking-tight first:mt-0">
      {children}
    </h3>
  );
}

function Hint({ children, ...props }: React.ComponentProps<"p">) {
  return (
    <p className="text-xs leading-relaxed text-muted-foreground" {...props}>
      {children}
    </p>
  );
}

function Prose({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-3 text-[14px] leading-relaxed [&_li]:marker:text-muted-foreground [&_ol]:flex [&_ol]:list-decimal [&_ol]:flex-col [&_ol]:gap-2 [&_ol]:pl-[22px] [&_ul]:flex [&_ul]:list-disc [&_ul]:flex-col [&_ul]:gap-2 [&_ul]:pl-[22px]">
      {children}
    </div>
  );
}

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id} className="text-[14px] font-medium">
        {label}{" "}
        <span className="text-xs font-normal text-muted-foreground">
          (opcional)
        </span>
      </Label>
      {children}
      <Hint>{hint}</Hint>
    </div>
  );
}

function AppearancePanel() {
  const s = useSettings();
  return (
    <Panel id="appearance">
      <H3>Tema</H3>
      <Segmented
        aria-label="Tema"
        value={s.theme}
        onValueChange={(v) => updateSettings({ theme: v as Theme })}
      >
        <RadioGroupItem value="auto">Auto</RadioGroupItem>
        <RadioGroupItem value="light">Claro</RadioGroupItem>
        <RadioGroupItem value="dark">Escuro</RadioGroupItem>
      </Segmented>
      <Hint>
        O tema automático alterna entre os temas claro e escuro, dependendo do
        modo de exibição do seu dispositivo.
      </Hint>
    </Panel>
  );
}

function PrivacyPanel() {
  const s = useSettings();
  const [cleared, setCleared] = useState(false);
  return (
    <Panel id="privacy">
      <H3>Política de Privacidade</H3>
      <Prose>
        <p>
          Não há contas, anúncios, rastreadores nem análise de uso. O app não
          guarda histórico dos links que você baixa.
        </p>
        <ul>
          <li>
            <strong>Links:</strong> O endereço é enviado ao servidor apenas para
            analisar e baixar a mídia.
          </li>
          <li>
            <strong>Arquivos:</strong> Ficam numa área temporária, são entregues
            ao navegador uma única vez e apagados em seguida (ou após 30
            minutos).
          </li>
          <li>
            <strong>Cookie, Referer e User-Agent:</strong> Valem só para a
            requisição em andamento. O cookie vai para um arquivo temporário
            apagado ao fim e nunca aparece no log.
          </li>
          <li>
            <strong>Neste navegador:</strong> Apenas são lembradas suas
            preferências (tema, modo debug, estilo de nome etc.). Cookie,
            Referer e User-Agent ficam apenas na memória da aba (
            <code>sessionStorage</code>), para valerem ao navegar entre as
            páginas, e somem ao fechá-la — nunca vão para o armazenamento
            permanente.
          </li>
        </ul>
        <Hint>
          Esta política descreve o comportamento do código. Quem hospeda uma
          instância é responsável pelos próprios logs de servidor.
        </Hint>
      </Prose>

      <H3>Opções de Privacidade</H3>
      <SwitchRow
        id="rememberToggle"
        label="Lembrar minhas Preferências"
        hint="Salva tema, modo debug e demais preferências neste navegador. Desligado, nada é guardado e tudo volta ao padrão ao recarregar."
        checked={s.remember}
        onCheckedChange={(v) => updateSettings({ remember: v })}
      />
      <div className="flex flex-wrap items-center gap-3.5 pt-1">
        <Button
          id="clearDataBtn"
          type="button"
          variant="destructive"
          onClick={() => {
            resetSettings();
            setCleared(true);
          }}
        >
          Limpar Dados Salvos
        </Button>
        <Hint id="clearDataHint">
          {cleared
            ? "Dados apagados: as preferências voltaram ao padrão."
            : "Apaga as preferências guardadas neste navegador e restaura o padrão."}
        </Hint>
      </div>
    </Panel>
  );
}

function AdvancedPanel() {
  const s = useSettings();
  return (
    <Panel id="advanced">
      <H3>DEBUG</H3>
      <SwitchRow
        id="debugToggle"
        label="Habilitar modo DEBUG"
        hint="Mostra na tela inicial, logo abaixo do campo do link, o diagnóstico técnico: status HTTP, bloqueios, tentativas e log completo."
        checked={s.debug}
        onCheckedChange={(v) => updateSettings({ debug: v })}
      />

      <H3>Metadados</H3>
      <Segmented
        aria-label="Estilo do nome do arquivo"
        value={s.filenameStyle}
        onValueChange={(v) =>
          updateSettings({ filenameStyle: v as FilenameStyle })
        }
      >
        <RadioGroupItem value="classic">Clássico</RadioGroupItem>
        <RadioGroupItem value="basic">Básico</RadioGroupItem>
        <RadioGroupItem value="pretty">Bonito</RadioGroupItem>
      </Segmented>
      <Hint>
        Define como os arquivos baixados são nomeados (padrão: Clássico).
        Exemplo: <code id="namePreview">{NAME_EXAMPLES[s.filenameStyle]}</code>
      </Hint>

      <H3>Conexão</H3>
      <Hint>
        Apenas mexa aqui se o site bloquear o download. Referer, User-Agent e
        cookie valem apenas para esta sessão (somem ao fechar a aba) e não são
        salvos de forma permanente.
      </Hint>
      <Field
        id="refererInput"
        label="Referer"
        hint="Página de origem informada ao servidor do vídeo. Em branco, usa o próprio link."
      >
        <Input
          id="refererInput"
          className="font-mono"
          placeholder="https://site.com/..."
          autoComplete="off"
          value={s.referer}
          onChange={(e) => updateSettings({ referer: e.target.value })}
        />
      </Field>
      <Field
        id="cookieInput"
        label="Cookie"
        hint="Cookies do seu navegador para páginas com login ou verificação. Fica só na memória da aba, é usado apenas nas requisições e não aparece no log."
      >
        <Input
          id="cookieInput"
          className="font-mono"
          placeholder="nome=valor; nome2=valor2"
          autoComplete="off"
          value={s.cookie}
          onChange={(e) => updateSettings({ cookie: e.target.value })}
        />
      </Field>
      <Field
        id="userAgentInput"
        label="User-Agent"
        hint={
          <>
            Use o mesmo User-Agent do navegador de onde veio o cookie (
            <code>navigator.userAgent</code> no console).
          </>
        }
      >
        <Input
          id="userAgentInput"
          className="font-mono"
          placeholder="Mozilla/5.0 (...) Chrome/..."
          autoComplete="off"
          value={s.userAgent}
          onChange={(e) => updateSettings({ userAgent: e.target.value })}
        />
      </Field>
      <SwitchRow
        id="impersonateToggle"
        label="Imitar navegador (curl_cffi)"
        hint="Faz a conexão parecer a de um navegador real. Ajuda contra bloqueios simples; desligue se o site rejeitar."
        checked={s.impersonate}
        onCheckedChange={(v) => updateSettings({ impersonate: v })}
      />
      <div className="flex items-center justify-between gap-4">
        <Label htmlFor="impersonateClient" className="text-[14px] font-medium">
          Navegador imitado
        </Label>
        <Select
          value={s.impersonateClient}
          onValueChange={(v) =>
            updateSettings({ impersonateClient: v as ImpersonateClient })
          }
          disabled={!s.impersonate}
        >
          <SelectTrigger id="impersonateClient" className="min-w-40">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="chrome">Chrome</SelectItem>
            <SelectItem value="safari">Safari</SelectItem>
            <SelectItem value="firefox">Firefox</SelectItem>
            <SelectItem value="edge">Edge</SelectItem>
          </SelectContent>
        </Select>
      </div>
      <SwitchRow
        id="fastModeToggle"
        label="Modo rápido"
        hint="Baixa em blocos de 10 MB e até 8 partes em paralelo. Desligue se o servidor limitar conexões."
        checked={s.fastMode}
        onCheckedChange={(v) => updateSettings({ fastMode: v })}
      />
      <SwitchRow
        id="aria2Toggle"
        label="Usar aria2c"
        hint="Delega o download ao aria2c (precisa estar instalado) com várias conexões por arquivo."
        checked={s.aria2}
        onCheckedChange={(v) => updateSettings({ aria2: v })}
      />
    </Panel>
  );
}

function GeneralPanel() {
  return (
    <Panel id="general">
      <H3>O que é</H3>
      <Prose>
        <p>
          O Octora é uma aplicação web de código aberto para salvar vídeos (e,
          opcionalmente, imagens) de páginas da internet. Você cola o link, o
          app analisa a mídia, mostra as qualidades disponíveis e entrega os
          arquivos direto no navegador.
        </p>
      </Prose>
      <H3>Como funciona</H3>
      <Prose>
        <ol>
          <li>
            Cole o link da página ou do vídeo, ele é analisado automaticamente.
          </li>
          <li>
            Escolha a qualidade, se quer o vídeo com ou sem áudio e, se houver,
            a legenda.
          </li>
          <li>
            Clique em <strong>Baixar</strong>. Os arquivos são temporários e
            apagados após o envio.
          </li>
        </ol>
      </Prose>
      <H3>Recursos</H3>
      <Prose>
        <ul>
          <li>Vídeo único ou vários vídeos por página, sem duplicados.</li>
          <li>
            Qualidades padronizadas de 8K a 144p, com áudio na melhor qualidade
            original ou vídeo mudo.
          </li>
          <li>
            Estilos de nome de arquivo (Configurações → Avançados): Clássico,
            Básico e Bonito.
          </li>
          <li>
            Legendas quando a mídia as oferece, e imagens como opção separada.
          </li>
          <li>Modo debug com diagnóstico técnico completo.</li>
        </ul>
      </Prose>
    </Panel>
  );
}

function TermsPanel() {
  return (
    <Panel id="terms">
      <H3>Termos Gerais</H3>
      <Prose>
        <p>
          Esta ferramenta simplifica o download de conteúdo da internet. Quem a
          usa é o único responsável pelo que baixa e por como distribui o
          resultado. O projeto é fornecido “como está”, sem garantias, e seus
          autores não têm responsabilidade pelo uso feito do conteúdo salvo.
        </p>
      </Prose>
      <H3>Responsabilidades do Usuário</H3>
      <Prose>
        <ul>
          <li>
            Baixe somente o que você tem direito de baixar, respeitando direitos
            autorais, licenças e os termos dos sites de origem.
          </li>
          <li>Credite sempre os criadores originais e use com bom senso.</li>
          <li>
            Não use a ferramenta para burlar proteções: o app não contorna DRM,
            CAPTCHA, desafios anti-bot nem login.
          </li>
        </ul>
      </Prose>
      <H3>Arquivos e Dados</H3>
      <Prose>
        <p>
          Os arquivos são processados numa área temporária e removidos após o
          envio. Veja a aba{" "}
          <Link className="underline underline-offset-4" to="/settings/privacy">
            Privacidade
          </Link>{" "}
          para detalhes.
        </p>
      </Prose>
    </Panel>
  );
}

function ContactCard({
  href,
  name,
  desc,
}: {
  href: string;
  name: string;
  desc: string;
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="flex flex-col gap-1.5 rounded-xl border bg-card p-3.5 text-foreground no-underline transition-colors hover:border-foreground"
    >
      <span className="inline-flex items-center gap-2 font-bold">
        {name} <ExternalLink className="size-[15px] text-muted-foreground" />
      </span>
      <span className="text-[12.5px] leading-relaxed text-muted-foreground">
        {desc}
      </span>
    </a>
  );
}

function CreditsPanel() {
  return (
    <Panel id="credits">
      <H3>Contato</H3>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(230px,1fr))] gap-3">
        <ContactCard
          href="https://github.com/vitorkeller"
          name="GitHub"
          desc="Código-Fonte, Issues e outros Projetos."
        />
        <ContactCard
          href="https://www.linkedin.com/in/vitorkeller/"
          name="LinkedIn"
          desc="Contato Profissional."
        />
      </div>

      <H3>Licença</H3>
      <Prose>
        <p>
          Este projeto é distribuído sob a <strong>Licença MIT</strong>: você
          pode usar, copiar, modificar e distribuir, inclusive comercialmente,
          desde que mantenha o aviso de copyright e a licença. O texto completo
          está no arquivo <code>LICENSE</code> do repositório.
        </p>
      </Prose>

      <H3>Créditos</H3>
      <Prose>
        <ul>
          <li>
            <strong>yt-dlp</strong> — Extração e download de mídia (Unlicense).
          </li>
          <li>
            <strong>FFmpeg</strong> — Junção de áudio e vídeo e validação dos
            arquivos (LGPL/GPL).
          </li>
          <li>
            <strong>FastAPI</strong> e <strong>Uvicorn</strong> — Servidor web
            (MIT/BSD).
          </li>
          <li>
            <strong>curl_cffi</strong> — Conexões que imitam navegadores (MIT).
          </li>
          <li>
            <strong>React</strong>, <strong>Vite</strong>,{" "}
            <strong>Tailwind CSS</strong>, <strong>shadcn/ui</strong> (Radix UI)
            e <strong>Lucide</strong> — Interface (MIT/ISC).
          </li>
          <li>
            <strong>Inter</strong> e <strong>IBM Plex Mono</strong> — Fontes da
            interface, Auto-Hospedadas (SIL Open Font License 1.1).
          </li>
        </ul>
      </Prose>
    </Panel>
  );
}

const PANELS: Record<string, () => React.JSX.Element> = {
  appearance: AppearancePanel,
  privacy: PrivacyPanel,
  advanced: AdvancedPanel,
  general: GeneralPanel,
  terms: TermsPanel,
  credits: CreditsPanel,
};

/** Página /settings/: navegação lateral e o conteúdo da aba direto na tela (sem pop-up). */
export function SettingsPage() {
  const { tab = "appearance" } = useParams();
  const current = SETTINGS_TABS.find((t) => t.slug === tab);

  useEffect(() => {
    document.title = `${current ? current.label : "Configurações"} · octora`;
    window.scrollTo({ top: 0 });
    return () => {
      document.title = "octora";
    };
  }, [current]);

  if (!current) return <NotFoundPage />;
  const ActivePanel = PANELS[current.slug];

  return (
    <div className="w-full pt-2 pb-12">
      <header>
        <h1 className="mb-5 text-[22px] font-bold tracking-tight">
          Configurações
        </h1>
      </header>
      <div className="grid grid-cols-[250px_minmax(0,1fr)] items-start gap-7 max-[860px]:grid-cols-1 max-[860px]:gap-5">
        <nav
          aria-label="Configurações"
          className="sticky top-[18px] flex flex-col gap-1 max-[860px]:static max-[860px]:flex-row max-[860px]:overflow-x-auto max-[860px]:pb-1.5"
        >
          {SETTINGS_TABS.map(({ slug, label, icon: Icon, color }) => (
            <div key={slug} className="contents">
              {slug === "general" && (
                <span className="mx-2 my-2 h-px bg-border max-[860px]:hidden" />
              )}
              <NavLink
                to={`/settings/${slug}`}
                data-tab={slug}
                className={cn(
                  "flex w-full items-center gap-3 rounded-lg px-2 py-2 text-[14.5px] leading-[1.35] font-medium text-foreground no-underline transition-colors hover:bg-accent max-[860px]:w-auto max-[860px]:flex-none max-[860px]:px-3 max-[860px]:py-2",
                  slug === current.slug &&
                    "bg-secondary text-foreground hover:bg-secondary",
                )}
                aria-current={slug === current.slug ? "page" : undefined}
              >
                <span
                  className={cn(
                    "grid size-[28px] flex-none place-items-center rounded-[5px] text-white",
                    color,
                  )}
                >
                  <Icon className="size-4 stroke-[1.65]" />
                </span>
                <span>{label}</span>
              </NavLink>
            </div>
          ))}
        </nav>
        <div id="settingsBody" className="min-w-0">
          <ActivePanel />
        </div>
      </div>
    </div>
  );
}
