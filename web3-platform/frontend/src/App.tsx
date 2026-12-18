import { useEffect, useState } from "react";
import { LANGS, setLang, useLang } from "./lib/i18n";
import Admin from "./pages/Admin";
import Enroll from "./pages/Enroll";
import Kiosk from "./pages/Kiosk";

type View = "kiosk" | "enroll" | "admin";

function viewFromHash(): View {
  const hash = window.location.hash.replace("#/", "");
  return hash === "enroll" || hash === "admin" ? hash : "kiosk";
}

export default function App() {
  const [view, setView] = useState<View>(viewFromHash());
  const [lang, t] = useLang();

  useEffect(() => {
    const onChange = () => setView(viewFromHash());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const tab = (target: View, label: string) => (
    <a href={`#/${target}`} className={`btn ${view === target ? "btn-primary" : "btn-ghost"}`}>
      {label}
    </a>
  );

  return (
    <div className="mx-auto max-w-6xl p-4 md:p-8">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t("app_title")}</h1>
          <p className="text-sm text-slate-400">{t("app_subtitle")}</p>
        </div>
        <nav className="flex flex-wrap items-center gap-2">
          {tab("kiosk", t("nav_kiosk"))}
          {tab("enroll", t("nav_enroll"))}
          {tab("admin", t("nav_admin"))}
        </nav>
      </header>

      <div className="mb-4 flex flex-wrap items-center gap-2" aria-label={t("language")}>
        {LANGS.map((entry) => (
          <button
            key={entry.code}
            className={`badge ${lang === entry.code ? "badge-ok" : "badge-off"}`}
            onClick={() => setLang(entry.code)}
          >
            {entry.label}
          </button>
        ))}
      </div>

      {view === "kiosk" && <Kiosk />}
      {view === "enroll" && <Enroll />}
      {view === "admin" && <Admin />}
    </div>
  );
}
