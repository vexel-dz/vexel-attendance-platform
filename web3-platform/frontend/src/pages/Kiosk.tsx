import { useEffect, useRef, useState } from "react";
import { api, PunchReceipt } from "../lib/api";
import { detectHardware, HardwareReport, startCamera, stopCamera } from "../lib/hardware";
import { useLang } from "../lib/i18n";
import { enqueuePunch, flushQueue, pendingCount } from "../lib/queue";

function HardwareBadges() {
  const [, t] = useLang();
  const [hw, setHw] = useState<HardwareReport | null>(null);

  useEffect(() => {
    detectHardware().then(setHw);
  }, []);

  if (!hw) return <p className="text-sm text-slate-400">{t("detecting")}</p>;
  const items: [string, boolean][] = [
    [t("hw_camera"), hw.camera],
    [t("hw_webauthn"), hw.webAuthn],
    [t("hw_platform_fp"), hw.platformAuthenticator],
    [t("hw_webusb"), hw.webUsb],
    [t("hw_webhid"), hw.webHid],
  ];
  return (
    <div className="flex flex-wrap gap-2">
      {items.map(([label, ok]) => (
        <span key={label} className={`badge ${ok ? "badge-ok" : "badge-off"}`}>
          {label}: {ok ? t("hw_ready") : t("hw_na")}
        </span>
      ))}
      {!hw.secureContext && <span className="badge badge-off">{t("hw_insecure")}</span>}
    </div>
  );
}

export default function Kiosk() {
  const [, t] = useLang();
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [code, setCode] = useState("");
  const [receipt, setReceipt] = useState<PunchReceipt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [queued, setQueued] = useState(0);

  // Replay queued punches when the app comes back online.
  useEffect(() => {
    async function flush() {
      const sent = await flushQueue(async (punch) => {
        try {
          await api.punch(punch.employee_code, punch.direction);
          return true;
        } catch {
          return false;
        }
      });
      if (sent > 0) setQueued(await pendingCount());
    }
    flush().catch(() => undefined);
    setQueued(0);
    pendingCount().then(setQueued).catch(() => undefined);
    window.addEventListener("online", flush);
    return () => window.removeEventListener("online", flush);
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    startCamera(video)
      .then((stream) => {
        streamRef.current = stream;
      })
      .catch(() => setError(t("camera_unavailable")));
    return () => stopCamera(streamRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function punch(direction?: "in" | "out") {
    if (!code.trim()) return;
    setBusy(true);
    setError(null);
    setReceipt(null);
    try {
      setReceipt(await api.punch(code.trim(), direction));
    } catch (err) {
      // Network failure -> keep it in the offline queue instead of losing it.
      await enqueuePunch({
        employee_code: code.trim(),
        direction,
        at: new Date().toISOString(),
      }).catch(() => undefined);
      setQueued(await pendingCount().catch(() => queued));
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("kiosk_title")}</h2>
        <HardwareBadges />
        <video
          ref={videoRef}
          muted
          playsInline
          className="mt-4 aspect-video w-full rounded-xl bg-black object-cover"
        />
        <p className="mt-2 text-xs text-slate-500">{t("kiosk_hint")}</p>
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("punch_title")}</h2>
        <input
          value={code}
          onChange={(event) => setCode(event.target.value.toUpperCase())}
          placeholder={t("punch_placeholder")}
          className="w-full rounded-xl border border-slate-600 bg-slate-950 px-4 py-3 font-mono outline-none focus:border-sky-400"
          autoFocus
        />
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn btn-primary" disabled={busy} onClick={() => punch("in")}>
            {t("punch_in")}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={() => punch("out")}>
            {t("punch_out")}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={() => punch()}>
            {t("punch_auto")}
          </button>
        </div>

        {receipt && (
          <div className="mt-4 rounded-xl border border-emerald-500/50 bg-emerald-500/10 p-4 text-sm">
            <p className="font-semibold text-emerald-300">
              {receipt.employee} · {receipt.direction === "in" ? t("checked_in") : t("checked_out")}
            </p>
            <p className="mt-1 text-slate-300">
              {t("at")} {receipt.at}
            </p>
            <p className="mt-2 break-all font-mono text-xs text-slate-400">
              {t("receipt")}: {receipt.receipt_hash}
            </p>
          </div>
        )}
        {error && (
          <div className="mt-4 rounded-xl border border-rose-500/50 bg-rose-500/10 p-4 text-sm text-rose-300">
            {error}
            {queued > 0 && (
              <p className="mt-1 text-xs text-rose-200">
                {t("queued_offline")}: {queued}
              </p>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
