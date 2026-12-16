import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { OptionsPanel } from "@/components/OptionsPanel";
import { ServicesNotice } from "@/components/ServicesNotice";
import type { Downloader } from "@/hooks/useDownloader";
import {
  reloadSettingsForTests,
  resetSettings,
  updateSettings,
} from "@/lib/settings";
import type { Analysis } from "@/lib/types";
import { SettingsPage } from "@/pages/SettingsPage";
import { Route, Routes } from "react-router-dom";

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  resetSettings();
  reloadSettingsForTests();
});

const tiers = [
  "8K",
  "4K",
  "1440p",
  "1080p",
  "720p",
  "480p",
  "360p",
  "240p",
  "144p",
].map((label, i) => ({
  label,
  height: 4320 / (i + 1),
  available: label !== "8K" && label !== "4K",
  exact: true,
  selector: `sel-${label}`,
  selector_mute: `mute-${label}`,
}));

function fakeDownloader(
  overrides: Partial<Downloader> = {},
  analysis: Partial<Analysis> = {},
): Downloader {
  const noop = () => undefined;
  return {
    analysis: {
      title: "Meu vídeo",
      videos: 1,
      duplicates: 0,
      images: 0,
      tiers,
      defaultTier: "1080p",
      subtitles: [],
      ...analysis,
    },
    tier: "1080p",
    audio: "with",
    subsOn: false,
    subsLang: "",
    imagesOn: false,
    busy: false,
    downloadLabel: "Baixar",
    setTier: noop,
    setAudio: noop,
    setSubsOn: noop,
    setSubsLang: noop,
    setImagesOn: noop,
    download: async () => undefined,
    ...overrides,
  } as unknown as Downloader;
}

describe("OptionsPanel (pós-carregamento)", () => {
  it("mostra as 9 qualidades, só duas opções de áudio e nenhum seletor de metadados", () => {
    render(<OptionsPanel d={fakeDownloader()} />);
    const tierGroup = screen.getByRole("radiogroup", {
      name: "Qualidade do vídeo",
    });
    expect(
      within(tierGroup)
        .getAllByRole("radio")
        .map((r) => r.textContent),
    ).toEqual([
      "8K",
      "4K",
      "1440p",
      "1080p",
      "720p",
      "480p",
      "360p",
      "240p",
      "144p",
    ]);
    expect(within(tierGroup).getByRole("radio", { name: "8K" })).toBeDisabled();
    expect(
      within(tierGroup).getByRole("radio", { name: "1080p" }),
    ).toBeChecked();

    const audio = within(
      screen.getByRole("radiogroup", { name: "Áudio do vídeo" }),
    ).getAllByRole("radio");
    expect(audio.map((r) => r.textContent)).toEqual([
      "Com áudio",
      "Mudo (sem áudio)",
    ]);
    expect(audio[0]).toBeChecked();

    expect(screen.queryByText(/metadado/i)).toBeNull();
    expect(screen.queryByText("Clássico")).toBeNull();
    expect(screen.queryByText("Legendas")).toBeNull();
  });

  it("seleção de legendas só aparece quando há legendas", () => {
    render(
      <OptionsPanel
        d={fakeDownloader({}, { subtitles: [{ lang: "pt", auto: false }] })}
      />,
    );
    expect(screen.getByText("Legendas")).toBeInTheDocument();
    expect(
      screen.getByRole("switch", { name: /Baixar legenda/ }),
    ).toBeInTheDocument();
  });

  it("escolher 'mudo' chama setAudio('mute')", () => {
    const setAudio = vi.fn();
    render(<OptionsPanel d={fakeDownloader({ setAudio })} />);
    fireEvent.click(screen.getByRole("radio", { name: "Mudo (sem áudio)" }));
    expect(setAudio).toHaveBeenCalledWith("mute");
  });
});

describe("ServicesNotice", () => {
  it("fica recolhido e abre como popover flutuante; Esc fecha", () => {
    render(<ServicesNotice />);
    const trigger = screen.getByRole("button", { name: /Serviços Suportados/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/todos os sites possíveis/)).toBeNull();
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/todos os sites possíveis/)).toBeInTheDocument();
    expect(
      screen.getByText(/poderá ser atualizado futuramente/),
    ).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText(/todos os sites possíveis/)).toBeNull();
  });
});

function renderSettings(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/settings/:tab?" element={<SettingsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("SettingsPage", () => {
  it("tem as 6 abas na navegação lateral", () => {
    renderSettings("/settings/");
    const nav = screen.getByRole("navigation", { name: "Configurações" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((a) => a.textContent),
    ).toEqual([
      "Aparência",
      "Privacidade",
      "Avançado",
      "Geral",
      "Termos",
      "Créditos e Comunidade",
    ]);
    expect(screen.getByText("Tema")).toBeInTheDocument(); // aba padrão: Aparência
  });

  it("Avançado: metadados (Clássico/Básico/Bonito) logo abaixo do modo debug", () => {
    renderSettings("/settings/advanced");
    const headings = screen
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);
    expect(headings.slice(0, 3)).toEqual(["DEBUG", "Metadados", "Conexão"]);
    const debug = screen.getByRole("switch", { name: /Habilitar modo DEBUG/ });
    const meta = screen.getByRole("radiogroup", {
      name: "Estilo do nome do arquivo",
    });
    expect(
      debug.compareDocumentPosition(meta) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      within(meta)
        .getAllByRole("radio")
        .map((r) => r.textContent),
    ).toEqual(["Clássico", "Básico", "Bonito"]);
    expect(within(meta).getByRole("radio", { name: "Clássico" })).toBeChecked();
  });

  it("trocar o estilo atualiza a prévia e a preferência salva", () => {
    renderSettings("/settings/advanced");
    fireEvent.click(screen.getByRole("radio", { name: "Bonito" }));
    expect(document.getElementById("namePreview")?.textContent).toContain(
      "(1080p, h264, site)",
    );
    expect(localStorage.getItem("octora.settings")).toContain(
      '"filenameStyle":"pretty"',
    );
  });

  it("ligar o debug salva a preferência", () => {
    renderSettings("/settings/advanced");
    fireEvent.click(
      screen.getByRole("switch", { name: /Habilitar modo DEBUG/ }),
    );
    expect(localStorage.getItem("octora.settings")).toContain('"debug":true');
  });

  it("aba inexistente mostra 'não encontrada'", () => {
    renderSettings("/settings/xyz");
    expect(screen.getByText("Página não encontrada")).toBeInTheDocument();
  });

  it("créditos com GitHub e LinkedIn", () => {
    renderSettings("/settings/credits");
    expect(screen.getByRole("link", { name: /GitHub/ })).toHaveAttribute(
      "href",
      "https://github.com/vitorkeller",
    );
    expect(screen.getByRole("link", { name: /LinkedIn/ })).toHaveAttribute(
      "href",
      "https://www.linkedin.com/in/vitorkeller/",
    );
  });

  it("não vaza o cookie para o armazenamento permanente", () => {
    updateSettings({ cookie: "a=1" });
    renderSettings("/settings/advanced");
    expect(
      (document.getElementById("cookieInput") as HTMLInputElement).value,
    ).toBe("a=1");
    expect(localStorage.getItem("octora.settings") ?? "").not.toContain("a=1");
  });
});
