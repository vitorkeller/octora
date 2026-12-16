import { buildFormData, parseSseEvent } from "./api";
import { buildLogText, DEFAULT_LOG } from "./debug";
import {
  describeCounts,
  formatBytes,
  languageLabel,
  normalizeUrl,
} from "./format";
import {
  DEFAULTS,
  getSettings,
  reloadSettingsForTests,
  resetSettings,
  updateSettings,
} from "./settings";

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  resetSettings();
  reloadSettingsForTests();
});

describe("normalizeUrl", () => {
  it("aceita http(s) e domínios sem protocolo", () => {
    expect(normalizeUrl(" https://a.com/x ")).toBe("https://a.com/x");
    expect(normalizeUrl("site.com/video?id=1")).toBe(
      "https://site.com/video?id=1",
    );
  });
  it("rejeita texto que não é link", () => {
    expect(normalizeUrl("olá mundo")).toBeNull();
    expect(normalizeUrl("")).toBeNull();
  });
});

describe("format", () => {
  it("formatBytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
  it("describeCounts", () => {
    const f = (kind: "video" | "subtitle" | "image") => ({
      kind,
      download_url: "/file/x",
    });
    expect(describeCounts([f("video"), f("video"), f("subtitle")])).toBe(
      "2 vídeos + 1 legenda",
    );
    expect(describeCounts([])).toBe("0 arquivos");
  });
  it("languageLabel marca legendas automáticas", () => {
    expect(languageLabel("en-orig", true)).toContain("(en)");
    expect(languageLabel("en-orig", true)).toContain("automática");
  });
});

describe("api", () => {
  it("buildFormData envia os mesmos campos que o backend espera", () => {
    const fd = buildFormData(
      "https://a.com",
      { ...DEFAULTS, filenameStyle: "pretty", cookie: "a=1" },
      {
        mute: true,
        selectedFormat: "sel",
        images: true,
        subtitle: { lang: "pt", auto: false },
      },
    );
    const got = Object.fromEntries(fd.entries());
    expect(got).toMatchObject({
      url: "https://a.com",
      selected_format: "sel",
      custom_cookie: "a=1",
      use_impersonate: "true",
      impersonate_client: "chrome",
      fast_mode: "true",
      use_aria2: "false",
      filename_style: "pretty",
      mute: "true",
      download_images: "true",
      subtitle_lang: "pt",
      subtitle_auto: "false",
    });
  });
  it("buildFormData usa 'com áudio' e nome Classic por padrão", () => {
    const got = Object.fromEntries(
      buildFormData("https://a.com", DEFAULTS).entries(),
    );
    expect(got.mute).toBe("false");
    expect(got.filename_style).toBe("classic");
  });
  it("parseSseEvent lê eventos 'data:'", () => {
    expect(
      parseSseEvent('data: {"type":"complete","download_url":"/file/x"}'),
    ).toEqual({ type: "complete", download_url: "/file/x" });
    expect(parseSseEvent(": comentário")).toBeNull();
  });
});

describe("settings", () => {
  it("Classic é o padrão de metadados", () => {
    expect(getSettings().filenameStyle).toBe("classic");
  });
  it("persiste preferências, mas Referer/User-Agent/cookie só ficam em sessionStorage", () => {
    updateSettings({
      theme: "light",
      filenameStyle: "basic",
      debug: true,
      cookie: "segredo=1",
      referer: "https://r.com",
      userAgent: "UA",
    });
    const permanent = localStorage.getItem("octora.settings") ?? "";
    expect(permanent).toContain('"filenameStyle":"basic"');
    expect(permanent).toContain('"debug":true');
    for (const secret of ["segredo", "referer", "userAgent", "cookie", "r.com"])
      expect(permanent).not.toContain(secret);
    expect(sessionStorage.getItem("octora.session")).toContain("segredo=1");

    reloadSettingsForTests();
    expect(getSettings()).toMatchObject({
      theme: "light",
      filenameStyle: "basic",
      debug: true,
      cookie: "segredo=1",
    });
  });
  it("com 'lembrar' desligado nada permanente é guardado", () => {
    updateSettings({ remember: false, theme: "dark" });
    expect(localStorage.getItem("octora.settings")).toBeNull();
    expect(localStorage.getItem("octora.remember")).toBe("0");
  });
  it("valores inválidos salvos são ignorados", () => {
    localStorage.setItem(
      "octora.settings",
      JSON.stringify({ theme: "neon", filenameStyle: "x", debug: "sim" }),
    );
    reloadSettingsForTests();
    expect(getSettings()).toMatchObject({
      theme: "auto",
      filenameStyle: "classic",
      debug: false,
    });
  });
  it("resetSettings limpa tudo e volta ao padrão", () => {
    updateSettings({ theme: "dark", cookie: "a=1" });
    resetSettings();
    expect(getSettings()).toEqual(DEFAULTS);
    expect(localStorage.getItem("octora.settings")).toBeNull();
    expect(sessionStorage.getItem("octora.session")).toBeNull();
  });
  it("o tema escuro liga a classe 'dark' (shadcn)", () => {
    updateSettings({ theme: "dark" });
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    updateSettings({ theme: "light" });
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });
});

describe("buildLogText", () => {
  it("sem linhas mostra o texto padrão", () => {
    expect(buildLogText({}, [])).toBe(DEFAULT_LOG);
  });
  it("traz comando, parâmetros e saída", () => {
    const text = buildLogText(
      {
        cli_preview: "yt-dlp X",
        url: "https://a.com",
        has_custom_cookie: true,
      },
      ["linha 1"],
    );
    expect(text).toContain("# Comando equivalente\nyt-dlp X");
    expect(text).toContain("cookie_enviado: sim");
    expect(text.endsWith("linha 1")).toBe(true);
  });
});
