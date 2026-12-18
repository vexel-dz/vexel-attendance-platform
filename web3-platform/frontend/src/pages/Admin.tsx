import { useEffect, useState } from "react";
import {
  Anchor,
  api,
  AuditVerify,
  MerkleProof,
  adminToken,
  setAdminToken,
} from "../lib/api";
import { useLang } from "../lib/i18n";

type PresenceEvent = { type: string; employee: string; direction: string; at: string };

export default function Admin() {
  const [lang, t] = useLang();
  const [token, setToken] = useState(adminToken());
  const [audit, setAudit] = useState<AuditVerify | null>(null);
  const [proofIndex, setProofIndex] = useState(0);
  const [proof, setProof] = useState<MerkleProof | null>(null);
  const [anchors, setAnchors] = useState<Anchor[]>([]);
  const [contract, setContract] = useState<{ address: string; chain_id: number } | null>(null);
  const [events, setEvents] = useState<PresenceEvent[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${proto}://${window.location.host}/ws/presence`);
    socket.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data) as PresenceEvent;
        setEvents((current) => [parsed, ...current].slice(0, 50));
      } catch {
        // ignore malformed frames
      }
    };
    return () => socket.close();
  }, []);

  async function run(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(String(err));
    }
  }

  function saveToken() {
    setAdminToken(token.trim());
    setToken(token.trim());
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <LoginBar />
      <SettingsPanel />
      <section className="card md:col-span-2">
        <h2 className="mb-3 text-lg font-semibold">{t("admin_token_title")}</h2>
        <div className="flex gap-2">
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder={t("admin_token_placeholder")}
            className="flex-1 rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 outline-none focus:border-sky-400"
          />
          <button className="btn btn-primary" onClick={saveToken}>
            {t("save")}
          </button>
        </div>
        <p className="mt-2 text-xs text-slate-500">{t("admin_token_hint")}</p>
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("audit_title")}</h2>
        <button
          className="btn btn-primary"
          onClick={() =>
            run(async () => {
              setAudit(await api.auditVerify());
            })
          }
        >
          {t("verify_chain")}
        </button>
        {audit && (
          <p className={`mt-3 text-sm ${audit.ok ? "text-emerald-300" : "text-rose-300"}`}>
            {audit.ok
              ? t("chain_ok", { n: audit.checked })
              : t("chain_tampered", { id: audit.first_bad_id ?? "?", n: audit.checked })}
          </p>
        )}
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("proof_title")}</h2>
        <div className="flex gap-2">
          <input
            type="number"
            min={0}
            value={proofIndex}
            onChange={(e) => setProofIndex(Number(e.target.value))}
            className="w-24 rounded-xl border border-slate-600 bg-slate-950 px-3 py-2 outline-none focus:border-sky-400"
          />
          <button
            className="btn btn-primary"
            onClick={() =>
              run(async () => {
                setProof(await api.merkleProof(proofIndex));
              })
            }
          >
            {t("get_proof")}
          </button>
        </div>
        {proof && (
          <div className="mt-3 space-y-1 font-mono text-xs text-slate-300">
            <p className={proof.verified ? "text-emerald-300" : "text-rose-300"}>
              {proof.verified ? t("proof_ok") : t("proof_failed")}
            </p>
            <p className="break-all">
              {t("proof_root")}: {proof.root}
            </p>
            <p className="break-all">
              {t("proof_leaf")}: {proof.leaf}
            </p>
            <p>
              {t("proof_siblings")}: {proof.proof.length}
            </p>
          </div>
        )}
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("anchors_title")}</h2>
        <button
          className="btn btn-primary"
          onClick={() =>
            run(async () => {
              setAnchors((await api.anchors()).anchors);
              setContract(await api.contract());
            })
          }
        >
          {t("refresh")}
        </button>
        {contract && (
          <p className="mt-3 break-all font-mono text-xs text-slate-400">
            {t("chain_contract", {
              chain: contract.chain_id,
              address: contract.address || t("not_deployed"),
            })}
          </p>
        )}
        <ul className="mt-3 space-y-2 text-xs">
          {anchors.map((anchor) => (
            <li key={anchor.id} className="rounded-lg border border-slate-700 p-2 font-mono">
              <p className="break-all text-slate-300">{anchor.merkle_root}</p>
              <p className="text-slate-500">
                {anchor.leaf_count} · {anchor.anchored_at} · {anchor.tx_hash ?? "pending tx"}
              </p>
            </li>
          ))}
          {anchors.length === 0 && <li className="text-slate-500">{t("no_anchors")}</li>}
        </ul>
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("presence_title")}</h2>
        <ul className="space-y-1 text-sm">
          {events.map((event, index) => (
            <li
              key={`${event.at}-${index}`}
              className="flex justify-between border-b border-slate-800 py-1"
            >
              <span className="font-mono">{event.employee}</span>
              <span className={event.direction === "in" ? "text-emerald-300" : "text-amber-300"}>
                {event.direction}
              </span>
              <span className="text-slate-500">{event.at}</span>
            </li>
          ))}
          {events.length === 0 && <li className="text-slate-500">{t("waiting_punches")}</li>}
        </ul>
      </section>

      <section className="card md:col-span-2">
        <h2 className="mb-3 text-lg font-semibold">{t("export_title")}</h2>
        <a
          className="btn btn-ghost inline-block"
          href={`/api/admin/export.csv?lang=${lang}`}
          target="_blank"
          rel="noreferrer"
        >
          {t("export_csv")}
        </a>
        <p className="mt-2 text-xs text-slate-500">{t("export_hint")}</p>
      </section>

      {error && (
        <p className="md:col-span-2 rounded-xl border border-rose-500/50 bg-rose-500/10 p-3 text-sm text-rose-300">
          {error}
        </p>
      )}
    </div>
  );
}

function LoginBar() {
  const [, t] = useLang();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [sso, setSso] = useState<{ enabled: boolean; provider_name: string }>({
    enabled: false,
    provider_name: "Casdoor",
  });
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/auth/sso/config")
      .then((r) => r.json())
      .then(setSso)
      .catch(() => undefined);
  }, []);

  async function localLogin() {
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      setAdminToken(data.token);
      setMessage(`OK · ${data.role}`);
      window.location.reload();
    } catch (err) {
      setMessage(String(err));
    }
  }

  async function ssoLogin() {
    try {
      const res = await fetch("/api/auth/sso/login");
      const data = await res.json();
      if (data.redirect_url) window.location.href = data.redirect_url;
      else setMessage(data.error ?? "SSO unavailable");
    } catch (err) {
      setMessage(String(err));
    }
  }

  return (
    <section className="card md:col-span-2">
      <h2 className="mb-3 text-lg font-semibold">{t("login_title")}</h2>
      <div className="flex flex-wrap gap-2">
        <input
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder={t("login_email")}
          className="flex-1 rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 outline-none focus:border-sky-400"
        />
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder={t("login_password")}
          className="flex-1 rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 outline-none focus:border-sky-400"
        />
        <button className="btn btn-primary" onClick={localLogin}>
          {t("login_button")}
        </button>
        {sso.enabled && (
          <button className="btn btn-ghost" onClick={ssoLogin}>
            {t("sso_button")} · {sso.provider_name}
          </button>
        )}
      </div>
      {message && <p className="mt-2 text-xs text-slate-400">{message}</p>}
    </section>
  );
}

function SettingsPanel() {
  const [, t] = useLang();
  const [orgMode, setOrgMode] = useState("corporate");
  const [ssoEnabled, setSsoEnabled] = useState(false);
  const [issuer, setIssuer] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [redirectUri, setRedirectUri] = useState("");
  const [erpMode, setErpMode] = useState("disabled");
  const [erpUrl, setErpUrl] = useState("");
  const [erpKey, setErpKey] = useState("");
  const [erpDb, setErpDb] = useState("");
  const [erpLogin, setErpLogin] = useState("");
  const [status, setStatus] = useState<string | null>(null);

  const authHeaders = { Authorization: `Bearer ${adminToken()}` };

  useEffect(() => {
    fetch("/api/admin/settings", { headers: authHeaders })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((data) => {
        setOrgMode(data.org_mode);
        setSsoEnabled(data.sso.enabled);
        setIssuer(data.sso.issuer_url);
        setClientId(data.sso.client_id);
        setClientSecret(data.sso.client_secret);
        setRedirectUri(data.sso.redirect_uri);
        setErpMode(data.erp.mode);
        setErpUrl(data.erp.url);
        setErpKey(data.erp.api_key);
        setErpDb(data.erp.db_name);
        setErpLogin(data.erp.login);
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save() {
    const res = await fetch("/api/admin/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json", ...authHeaders },
      body: JSON.stringify({
        org_mode: orgMode,
        sso: {
          enabled: ssoEnabled,
          issuer_url: issuer,
          client_id: clientId,
          client_secret: clientSecret,
          redirect_uri: redirectUri,
        },
        erp: { mode: erpMode, url: erpUrl, api_key: erpKey, db_name: erpDb, login: erpLogin },
      }),
    });
    setStatus(res.ok ? "saved" : await res.text());
  }

  async function call(path: string, method = "GET") {
    const res = await fetch(path, { method, headers: authHeaders });
    setStatus((await res.text()).slice(0, 300));
  }

  const input =
    "rounded-xl border border-slate-600 bg-slate-950 px-3 py-2 text-sm outline-none focus:border-sky-400";

  return (
    <section className="card md:col-span-2">
      <h2 className="mb-3 text-lg font-semibold">{t("settings_title")}</h2>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold">{t("org_mode")}:</span>
        {["corporate", "academic"].map((mode) => (
          <button
            key={mode}
            className={`badge ${orgMode === mode ? "badge-ok" : "badge-off"}`}
            onClick={() => setOrgMode(mode)}
          >
            {mode === "corporate" ? t("org_corporate") : t("org_academic")}
          </button>
        ))}
      </div>

      <h3 className="mb-2 text-sm font-semibold text-slate-300">{t("sso_section")}</h3>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={ssoEnabled} onChange={(e) => setSsoEnabled(e.target.checked)} />
          {t("sso_enabled")}
        </label>
        <input className={input} value={issuer} onChange={(e) => setIssuer(e.target.value)} placeholder={t("sso_issuer")} />
        <input className={input} value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder={t("sso_client_id")} />
        <input className={input} value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} placeholder={t("sso_client_secret")} />
        <input className={input} value={redirectUri} onChange={(e) => setRedirectUri(e.target.value)} placeholder={t("sso_redirect_uri")} />
        <button className="btn btn-ghost" onClick={() => call("/api/admin/sso/test")}>
          {t("test_sso")}
        </button>
      </div>

      <h3 className="mb-2 text-sm font-semibold text-slate-300">{t("erp_section")}</h3>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <select className={input} value={erpMode} onChange={(e) => setErpMode(e.target.value)}>
          <option value="disabled">disabled</option>
          <option value="dolibarr">dolibarr</option>
          <option value="odoo">odoo</option>
        </select>
        <input className={input} value={erpUrl} onChange={(e) => setErpUrl(e.target.value)} placeholder={t("erp_url")} />
        <input className={input} type="password" value={erpKey} onChange={(e) => setErpKey(e.target.value)} placeholder={t("erp_api_key")} />
        <input className={input} value={erpDb} onChange={(e) => setErpDb(e.target.value)} placeholder={t("erp_db")} />
        <input className={input} value={erpLogin} onChange={(e) => setErpLogin(e.target.value)} placeholder={t("erp_login")} />
        <button className="btn btn-ghost" onClick={() => call("/api/admin/erp/test")}>
          {t("test_erp")}
        </button>
        <button className="btn btn-ghost" onClick={() => call("/api/admin/erp/import", "POST")}>
          {t("import_employees")}
        </button>
      </div>

      <div className="flex items-center gap-2">
        <button className="btn btn-primary" onClick={save}>
          {t("save_settings")}
        </button>
        {status && <span className="text-xs text-slate-400">{status}</span>}
      </div>
    </section>
  );
}
