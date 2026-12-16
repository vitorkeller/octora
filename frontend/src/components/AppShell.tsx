import { Download, Settings as SettingsIcon } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { Logo } from "@/components/Logo";
import { cn } from "@/lib/utils";

const tabClass =
  "flex w-full flex-col items-center justify-center gap-[3px] rounded-[11px] px-[3px] py-[10px] text-[11px] font-medium leading-tight text-foreground/75 no-underline transition-[transform,background-color,color,opacity] duration-200 hover:bg-foreground/[0.06] hover:text-foreground hover:opacity-100 active:scale-[0.95] max-md:w-[88px] max-md:flex-none max-md:flex-col max-md:gap-[3px] max-md:px-2 max-md:py-[6px]";

const activeTabClass =
  "bg-foreground text-background opacity-100 hover:bg-foreground hover:text-background active:scale-100";

/** Estrutura comum: barra lateral (início e configurações) + conteúdo. No celular vira uma barra flutuante embaixo. */
export function AppShell() {
  return (
    <div className="flex min-h-dvh w-full bg-background text-foreground">
      <nav
        id="sidebar"
        aria-label="Navegação principal"
        className={cn(
          "sticky top-0 flex h-dvh w-[100px] flex-none flex-col bg-card select-none",
          "max-md:fixed max-md:top-auto max-md:bottom-0 max-md:left-0 max-md:z-30 max-md:h-[64px] max-md:w-full max-md:flex-row max-md:items-center max-md:justify-center max-md:border-t max-md:border-white/[0.10] max-md:py-1",
        )}
      >
        <div
          id="octora-logo"
          className="flex items-center justify-center px-5 pt-6 pb-6 max-md:hidden"
        >
          <NavLink
            to="/"
            aria-label="octora — início"
            className="grid place-items-center text-foreground transition-transform duration-200 hover:scale-105"
          >
            <Logo className="h-8 w-8" />
          </NavLink>
        </div>

        <div
          id="sidebar-tabs"
          role="tablist"
          className="flex h-full w-full flex-1 flex-col justify-between px-1 pt-1 pb-[10px] max-md:h-full max-md:w-auto max-md:flex-row max-md:items-center max-md:justify-center max-md:gap-2 max-md:px-2 max-md:py-0"
        >
          <div
            id="sidebar-actions"
            className="flex flex-col gap-1 max-md:flex-row max-md:items-center max-md:gap-0"
          >
            <NavLink
              to="/"
              end
              id="homeBtn"
              className={({ isActive }) =>
                cn(tabClass, isActive && activeTabClass)
              }
            >
              <Download className="size-[22px] stroke-[1.5]" />
              <span>Salvar</span>
            </NavLink>
          </div>

          <div
            id="sidebar-info"
            className="flex flex-col gap-1 max-md:flex-row max-md:items-center max-md:gap-0"
          >
            <NavLink
              to="/settings/"
              id="settingsBtn"
              className={({ isActive }) =>
                cn(tabClass, isActive && activeTabClass)
              }
            >
              <SettingsIcon className="size-[22px] stroke-[1.5]" />
              <span>Configurações</span>
            </NavLink>
          </div>
        </div>
      </nav>

      <main
        id="content"
        className="flex min-w-0 flex-1 flex-col border-l border-white/[0.10] bg-background px-6 py-6 max-md:border-l-0 max-md:px-3.5 max-md:pt-3 max-md:pb-24"
      >
        <Outlet />
      </main>
    </div>
  );
}
