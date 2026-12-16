/* Preferências do usuário: valores padrão, persistência no navegador e tema.
   Referer, User-Agent e cookie valem só para a sessão: ficam em sessionStorage (memória da aba, para valerem
   ao navegar entre a tela inicial e /settings/) e nunca vão para o armazenamento permanente. */

import { useSyncExternalStore } from "react";

import type { Settings } from "./types";

const STORAGE_KEY = "octora.settings";
const FLAG_KEY = "octora.remember";
const SESSION_KEY = "octora.session";

export const SESSION_ONLY = ["referer", "userAgent", "cookie"] as const;

export const DEFAULTS: Settings = {
  theme: "auto",
  remember: true,
  debug: false,
  impersonate: true,
  impersonateClient: "chrome",
  fastMode: true,
  aria2: false,
  filenameStyle: "classic",
  referer: "",
  userAgent: "",
  cookie: "",
};

const ALLOWED: Partial<Record<keyof Settings, readonly string[]>> = {
  theme: ["auto", "light", "dark"],
  impersonateClient: ["chrome", "safari", "firefox", "edge"],
  filenameStyle: ["classic", "basic", "pretty"],
};

function isSessionKey(key: string): boolean {
  return (SESSION_ONLY as readonly string[]).includes(key);
}

function read(storage: () => Storage, key: string): string | null {
  try {
    return storage().getItem(key);
  } catch {
    return null;
  }
}
function write(storage: () => Storage, key: string, value: string) {
  try {
    storage().setItem(key, value);
  } catch {
    /* armazenamento indisponível */
  }
}
function remove(storage: () => Storage, key: string) {
  try {
    storage().removeItem(key);
  } catch {
    /* armazenamento indisponível */
  }
}
const local = () => window.localStorage;
const session = () => window.sessionStorage;

/** Lê o que foi salvo (permanente + sessão) e devolve as preferências já validadas. */
export function loadSettings(): Settings {
  const result: Settings = { ...DEFAULTS };

  const rawSession = read(session, SESSION_KEY);
  if (rawSession) {
    try {
      const saved = JSON.parse(rawSession) as Record<string, unknown>;
      for (const key of SESSION_ONLY) {
        if (typeof saved[key] === "string") result[key] = saved[key] as string;
      }
    } catch {
      /* dados corrompidos: ignora */
    }
  }

  if (read(local, FLAG_KEY) === "0") {
    result.remember = false;
    return result;
  }
  const raw = read(local, STORAGE_KEY);
  if (!raw) return result;
  try {
    const saved = JSON.parse(raw) as Record<string, unknown>;
    for (const key of Object.keys(DEFAULTS) as (keyof Settings)[]) {
      if (isSessionKey(key) || !(key in saved)) continue;
      const allowed = ALLOWED[key];
      if (allowed && !allowed.includes(saved[key] as string)) continue;
      if (typeof saved[key] === typeof DEFAULTS[key])
        (result[key] as unknown) = saved[key];
    }
  } catch {
    /* dados corrompidos: mantém o padrão */
  }
  return result;
}

function persist(settings: Settings) {
  const sessionData: Record<string, string> = {};
  for (const key of SESSION_ONLY) sessionData[key] = settings[key];
  write(session, SESSION_KEY, JSON.stringify(sessionData));

  if (!settings.remember) {
    remove(local, STORAGE_KEY);
    write(local, FLAG_KEY, "0");
    return;
  }
  remove(local, FLAG_KEY);
  const persistable: Record<string, unknown> = {};
  for (const key of Object.keys(DEFAULTS)) {
    if (!isSessionKey(key)) persistable[key] = settings[key as keyof Settings];
  }
  write(local, STORAGE_KEY, JSON.stringify(persistable));
}

/** Aplica o tema: define data-theme e a classe "dark" (usada pelo Tailwind/shadcn). */
export function applyTheme(theme: Settings["theme"]) {
  const root = document.documentElement;
  const dark =
    theme === "dark" ||
    (theme === "auto" &&
      window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  root.dataset.theme = theme;
  root.classList.toggle("dark", Boolean(dark));
}

/* ---------- Store (useSyncExternalStore) ---------- */

let current: Settings = DEFAULTS;
let loaded = false;
const listeners = new Set<() => void>();

function ensureLoaded() {
  if (!loaded) {
    current = loadSettings();
    loaded = true;
  }
}

function emit() {
  for (const listener of listeners) listener();
}

export function getSettings(): Settings {
  ensureLoaded();
  return current;
}

export function updateSettings(patch: Partial<Settings>) {
  ensureLoaded();
  const next: Settings = { ...current, ...patch };
  for (const key of Object.keys(patch) as (keyof Settings)[]) {
    const value = next[key];
    if (typeof value === "string" && typeof DEFAULTS[key] === "string")
      (next[key] as unknown) = value.trim();
  }
  current = next;
  if (patch.remember === true) remove(local, FLAG_KEY);
  persist(current);
  if (patch.theme) applyTheme(current.theme);
  emit();
}

/** Apaga o que foi guardado e volta ao padrão (as preferências deixam de ser lembradas até serem religadas). */
export function resetSettings() {
  remove(local, STORAGE_KEY);
  remove(local, FLAG_KEY);
  remove(session, SESSION_KEY);
  current = { ...DEFAULTS };
  loaded = true;
  applyTheme(current.theme);
  emit();
}

/** Somente para testes: descarta o estado em memória para reler o armazenamento. */
export function reloadSettingsForTests() {
  loaded = false;
  ensureLoaded();
  emit();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSettings(): Settings {
  return useSyncExternalStore(subscribe, getSettings, getSettings);
}
