import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { embedFace, livenessCheck, loadModels, modelsAvailable } from "../lib/face";
import { registerFingerprint, startCamera, stopCamera } from "../lib/hardware";
import { useLang } from "../lib/i18n";

/** 10-second enrollment wizard: face embedding and/or fingerprint, then save. */
export default function Enroll() {
  const [, t] = useLang();
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [code, setCode] = useState("");
  const [fullName, setFullName] = useState("");
  const [department, setDepartment] = useState("");
  const [faceEmbedding, setFaceEmbedding] = useState<number[] | null>(null);
  const [credential, setCredential] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modelReady, setModelReady] = useState(false);

  useEffect(() => {
    loadModels().then(setModelReady);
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

  async function captureFace() {
    const video = videoRef.current;
    if (!video) return;
    setError(null);
    try {
      if (!modelReady || !modelsAvailable()) {
        setError(t("model_missing_error"));
        return;
      }
      setStatus(t("liveness_checking"));
      const alive = await livenessCheck(video);
      if (!alive) {
        setError(t("liveness_failed"));
        return;
      }
      setStatus(t("embedding_computing"));
      setFaceEmbedding(await embedFace(video));
      setStatus(t("face_capture_note"));
    } catch (err) {
      setError(String(err));
    }
  }

  async function captureFingerprint() {
    setError(null);
    try {
      setStatus(t("touch_reader"));
      setCredential(await registerFingerprint(fullName || code || "employee"));
      setStatus(t("fp_capture_note"));
    } catch (err) {
      setError(String(err));
    }
  }

  async function save() {
    setError(null);
    try {
      const result = await api.enroll({
        code,
        full_name: fullName,
        department: department || undefined,
        face_embedding: faceEmbedding ?? undefined,
        webauthn_credential: credential ?? undefined,
      });
      setStatus(`${t("enroll_done")} ${result.code}.`);
      setCode("");
      setFullName("");
      setDepartment("");
      setFaceEmbedding(null);
      setCredential(null);
    } catch (err) {
      setError(String(err));
    }
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("capture_title")}</h2>
        <video
          ref={videoRef}
          muted
          playsInline
          className="aspect-video w-full rounded-xl bg-black object-cover"
        />
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn btn-primary" onClick={captureFace}>
            {t("capture_face")}
          </button>
          <button className="btn btn-ghost" onClick={captureFingerprint}>
            {t("scan_fingerprint")}
          </button>
        </div>
        <p className="mt-2 text-xs text-slate-500">
          {t("face_model")}: {modelReady ? t("face_model_loaded") : t("face_model_missing")} ·{" "}
          {t("usb_support_hint")}
        </p>
      </section>

      <section className="card">
        <h2 className="mb-3 text-lg font-semibold">{t("employee_title")}</h2>
        <div className="flex flex-col gap-3">
          <input
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            placeholder={t("field_code")}
            className="rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 font-mono outline-none focus:border-sky-400"
          />
          <input
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder={t("field_name")}
            className="rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 outline-none focus:border-sky-400"
          />
          <input
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            placeholder={t("field_department")}
            className="rounded-xl border border-slate-600 bg-slate-950 px-4 py-2 outline-none focus:border-sky-400"
          />
          <div className="flex flex-wrap gap-2 text-sm">
            <span className={`badge ${faceEmbedding ? "badge-ok" : "badge-off"}`}>
              {faceEmbedding ? t("face_captured") : t("face_none")}
            </span>
            <span className={`badge ${credential ? "badge-ok" : "badge-off"}`}>
              {credential ? t("fp_registered") : t("fp_none")}
            </span>
          </div>
          <button className="btn btn-primary" disabled={!code || !fullName} onClick={save}>
            {t("enroll_button")}
          </button>
        </div>
        {status && <p className="mt-3 text-sm text-emerald-300">{status}</p>}
        {error && <p className="mt-3 text-sm text-rose-300">{error}</p>}
      </section>
    </div>
  );
}
