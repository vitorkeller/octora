import { useEffect } from "react";
import { Route, Routes } from "react-router-dom";

import { AppShell } from "@/components/AppShell";
import { DownloadQueue } from "@/components/DownloadQueue";
import { applyTheme, useSettings } from "@/lib/settings";
import { HomePage } from "@/pages/HomePage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SettingsPage } from "@/pages/SettingsPage";

export default function App() {
  const { theme } = useSettings();

  // Aplica o tema e acompanha o modo claro/escuro do sistema quando o tema é "auto".
  useEffect(() => {
    applyTheme(theme);
    if (theme !== "auto") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme("auto");
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [theme]);

  return (
    <>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<HomePage />} />
          <Route path="settings/:tab?" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
      <DownloadQueue />
    </>
  );
}
