// Offline i18n for English, French and Arabic (Arabic is RTL).
// Every label used by the UI lives here; no network lookup, no ICU data fetch.

import { useSyncExternalStore } from "react";

export type Lang = "en" | "fr" | "ar";

export const LANGS: { code: Lang; label: string }[] = [
  { code: "en", label: "English" },
  { code: "fr", label: "Français" },
  { code: "ar", label: "العربية" },
];

type Dict = Record<string, string>;

const en: Dict = {
  app_title: "Vexel Attendance",
  app_subtitle: "Offline LAN platform · local EVM audit anchors · any-browser hardware",
  nav_kiosk: "Kiosk",
  nav_enroll: "Enroll",
  nav_admin: "Admin",
  language: "Language",
  kiosk_title: "Universal kiosk",
  detecting: "Detecting hardware…",
  hw_camera: "Camera",
  hw_webauthn: "WebAuthn",
  hw_platform_fp: "Platform fingerprint",
  hw_webusb: "WebUSB",
  hw_webhid: "WebHID",
  hw_ready: "ready",
  hw_na: "n/a",
  hw_insecure: "Not a secure context - install the CA from /ca/root.crt and use HTTPS",
  camera_unavailable: "Camera unavailable - check HTTPS trust and permissions.",
  kiosk_hint: "Auto-detected: camera for face, WebAuthn for fingerprint keys, USB/HID for scanners.",
  punch_title: "Punch",
  punch_placeholder: "Employee code (EMP-0001) or badge scan",
  punch_in: "Check in",
  punch_out: "Check out",
  punch_auto: "Auto",
  checked_in: "checked in",
  checked_out: "checked out",
  at: "at",
  receipt: "receipt",
  capture_title: "Capture",
  employee_title: "Employee",
  capture_face: "Capture face",
  scan_fingerprint: "Scan fingerprint",
  face_model: "Face model",
  face_model_loaded: "loaded from local bundle",
  face_model_missing: "not bundled yet",
  usb_support_hint: "USB FIDO2, Windows Hello and Touch ID are supported through WebAuthn.",
  field_code: "Code (EMP-0001)",
  field_name: "Full name",
  field_department: "Department (optional)",
  face_none: "face: none",
  face_captured: "face: captured",
  fp_none: "fingerprint: none",
  fp_registered: "fingerprint: registered",
  enroll_button: "Enroll employee",
  enroll_done: "Enrolled",
  liveness_checking: "Checking liveness…",
  liveness_failed: "Liveness check failed - hold still in front of the camera and try again.",
  embedding_computing: "Computing local embedding…",
  face_capture_note: "Face captured (stored as embedding only, never an image).",
  model_missing_error: "Face model not bundled (/models/face_embedding.onnx missing). Fingerprint enrollment still works.",
  touch_reader: "Touch your fingerprint reader…",
  fp_capture_note: "Fingerprint credential registered.",
  admin_token_title: "Admin token",
  admin_token_placeholder: "ADMIN_TOKEN from .env",
  admin_token_hint: "Kept in sessionStorage only - never written to disk or to the chain.",
  save: "Save",
  audit_title: "Tamper audit",
  verify_chain: "Verify hash chain",
  chain_ok: "Chain OK - {n} entries verified.",
  chain_tampered: "TAMPERED at audit id {id} (checked {n}).",
  proof_title: "Merkle proof verifier",
  get_proof: "Get proof",
  proof_ok: "Proof verifies against root",
  proof_failed: "Proof FAILED",
  proof_root: "root",
  proof_leaf: "leaf",
  proof_siblings: "siblings",
  anchors_title: "On-chain anchors",
  refresh: "Refresh",
  chain_contract: "chain {chain} · contract {address}",
  not_deployed: "(not deployed yet)",
  no_anchors: "No anchors yet.",
  presence_title: "Live presence board",
  waiting_punches: "Waiting for punches…",
  export_title: "Export",
  export_csv: "Attendance CSV",
  export_hint: "The CSV endpoint requires the Bearer token - use the backend directly or a client that can send the header.",
  login_title: "Sign in",
  login_email: "Email",
  login_password: "Password",
  login_button: "Sign in",
  sso_button: "Sign in with SSO",
  settings_title: "Platform settings",
  org_mode: "Organization mode",
  org_corporate: "Corporate / Factory",
  org_academic: "Academic / Training",
  sso_section: "Casdoor SSO",
  sso_enabled: "Enabled",
  sso_issuer: "Issuer URL (LAN)",
  sso_client_id: "Client ID",
  sso_client_secret: "Client secret",
  sso_redirect_uri: "Redirect URI",
  test_sso: "Test OIDC discovery",
  erp_section: "ERP integration (Dolibarr / Odoo)",
  erp_url: "LAN URL",
  erp_api_key: "API key / password",
  erp_db: "Odoo database",
  erp_login: "ERP login",
  test_erp: "Test connection",
  import_employees: "Import employees",
  save_settings: "Save settings",
  queued_offline: "queued offline",
};

const fr: Dict = {
  app_title: "Vexel Pointage",
  app_subtitle: "Plateforme LAN hors ligne · ancrage d'audit EVM local · matériel via navigateur",
  nav_kiosk: "Borne",
  nav_enroll: "Inscription",
  nav_admin: "Admin",
  language: "Langue",
  kiosk_title: "Borne universelle",
  detecting: "Détection du matériel…",
  hw_camera: "Caméra",
  hw_webauthn: "WebAuthn",
  hw_platform_fp: "Empreinte plateforme",
  hw_webusb: "WebUSB",
  hw_webhid: "WebHID",
  hw_ready: "prêt",
  hw_na: "indisponible",
  hw_insecure: "Contexte non sécurisé - installez le CA depuis /ca/root.crt et utilisez HTTPS",
  camera_unavailable: "Caméra indisponible - vérifiez le certificat HTTPS et les permissions.",
  kiosk_hint: "Détecté automatiquement : caméra pour le visage, WebAuthn pour l'empreinte, USB/HID pour les scanners.",
  punch_title: "Pointage",
  punch_placeholder: "Code employé (EMP-0001) ou badge",
  punch_in: "Entrée",
  punch_out: "Sortie",
  punch_auto: "Auto",
  checked_in: "entrée enregistrée",
  checked_out: "sortie enregistrée",
  at: "à",
  receipt: "reçu",
  capture_title: "Capture",
  employee_title: "Employé",
  capture_face: "Capturer le visage",
  scan_fingerprint: "Scanner l'empreinte",
  face_model: "Modèle visage",
  face_model_loaded: "chargé depuis le bundle local",
  face_model_missing: "pas encore inclus",
  usb_support_hint: "Clés FIDO2 USB, Windows Hello et Touch ID sont pris en charge via WebAuthn.",
  field_code: "Code (EMP-0001)",
  field_name: "Nom complet",
  field_department: "Département (optionnel)",
  face_none: "visage : aucun",
  face_captured: "visage : capturé",
  fp_none: "empreinte : aucune",
  fp_registered: "empreinte : enregistrée",
  enroll_button: "Inscrire l'employé",
  enroll_done: "Inscrit",
  liveness_checking: "Vérification de la présence…",
  liveness_failed: "Échec du test de présence - restez immobile devant la caméra et réessayez.",
  embedding_computing: "Calcul de l'empreinte locale…",
  face_capture_note: "Visage capturé (stocké en embedding uniquement, jamais en image).",
  model_missing_error: "Modèle visage absent (/models/face_embedding.onnx manquant). L'inscription d'empreinte reste disponible.",
  touch_reader: "Touchez votre lecteur d'empreintes…",
  fp_capture_note: "Identifiant d'empreinte enregistré.",
  admin_token_title: "Jeton admin",
  admin_token_placeholder: "ADMIN_TOKEN du fichier .env",
  admin_token_hint: "Conservé en sessionStorage uniquement - jamais écrit sur disque ni sur la chaîne.",
  save: "Enregistrer",
  audit_title: "Audit d'intégrité",
  verify_chain: "Vérifier la chaîne de hachage",
  chain_ok: "Chaîne valide - {n} entrées vérifiées.",
  chain_tampered: "ALTÉRÉE à l'id d'audit {id} (vérifiées {n}).",
  proof_title: "Vérificateur de preuve Merkle",
  get_proof: "Obtenir la preuve",
  proof_ok: "La preuve correspond à la racine",
  proof_failed: "Échec de la preuve",
  proof_root: "racine",
  proof_leaf: "feuille",
  proof_siblings: "frères",
  anchors_title: "Ancrages on-chain",
  refresh: "Rafraîchir",
  chain_contract: "chaîne {chain} · contrat {address}",
  not_deployed: "(pas encore déployé)",
  no_anchors: "Aucun ancrage pour l'instant.",
  presence_title: "Tableau de présence en direct",
  waiting_punches: "En attente de pointages…",
  export_title: "Export",
  export_csv: "CSV de pointage",
  export_hint: "L'endpoint CSV exige le jeton Bearer - utilisez le backend directement ou un client capable d'envoyer l'en-tête.",
  login_title: "Connexion",
  login_email: "Email",
  login_password: "Mot de passe",
  login_button: "Se connecter",
  sso_button: "Connexion SSO",
  settings_title: "Paramètres de la plateforme",
  org_mode: "Mode d'organisation",
  org_corporate: "Entreprise / Usine",
  org_academic: "Académique / Formation",
  sso_section: "SSO Casdoor",
  sso_enabled: "Activé",
  sso_issuer: "URL de l'émetteur (LAN)",
  sso_client_id: "Client ID",
  sso_client_secret: "Secret client",
  sso_redirect_uri: "URI de redirection",
  test_sso: "Tester la découverte OIDC",
  erp_section: "Intégration ERP (Dolibarr / Odoo)",
  erp_url: "URL LAN",
  erp_api_key: "Clé API / mot de passe",
  erp_db: "Base Odoo",
  erp_login: "Identifiant ERP",
  test_erp: "Tester la connexion",
  import_employees: "Importer les employés",
  save_settings: "Enregistrer",
  queued_offline: "en attente hors ligne",
};

const ar: Dict = {
  app_title: "فيكسل للحضور",
  app_subtitle: "منصة محلية بدون إنترنت · توثيق تدقيق محلي على EVM · أجهزة عبر المتصفح",
  nav_kiosk: "نقطة الحضور",
  nav_enroll: "تسجيل",
  nav_admin: "الإدارة",
  language: "اللغة",
  kiosk_title: "نقطة حضور عالمية",
  detecting: "جارٍ اكتشاف العتاد…",
  hw_camera: "الكاميرا",
  hw_webauthn: "WebAuthn",
  hw_platform_fp: "بصمة المنصة",
  hw_webusb: "WebUSB",
  hw_webhid: "WebHID",
  hw_ready: "جاهز",
  hw_na: "غير متاح",
  hw_insecure: "سياق غير آمن - ثبّت الشهادة من /ca/root.crt واستخدم HTTPS",
  camera_unavailable: "الكاميرا غير متاحة - تحقق من شهادة HTTPS والأذونات.",
  kiosk_hint: "يُكتشف تلقائيًا: كاميرا للوجه، WebAuthn لبصمة الإصبع، USB/HID للماسحات.",
  punch_title: "تسجيل",
  punch_placeholder: "رمز الموظف (EMP-0001) أو مسح الشارة",
  punch_in: "تسجيل حضور",
  punch_out: "تسجيل خروج",
  punch_auto: "تلقائي",
  checked_in: "تم تسجيل الحضور",
  checked_out: "تم تسجيل الخروج",
  at: "في",
  receipt: "إيصال",
  capture_title: "التقاط",
  employee_title: "الموظف",
  capture_face: "التقاط الوجه",
  scan_fingerprint: "مسح البصمة",
  face_model: "نموذج الوجه",
  face_model_loaded: "محمّل من الحزمة المحلية",
  face_model_missing: "غير مضمّن بعد",
  usb_support_hint: "مفاتيح FIDO2 عبر USB وWindows Hello وTouch ID مدعومة عبر WebAuthn.",
  field_code: "الرمز (EMP-0001)",
  field_name: "الاسم الكامل",
  field_department: "القسم (اختياري)",
  face_none: "الوجه: لا يوجد",
  face_captured: "الوجه: تم الالتقاط",
  fp_none: "البصمة: لا توجد",
  fp_registered: "البصمة: مسجلة",
  enroll_button: "تسجيل الموظف",
  enroll_done: "تم التسجيل",
  liveness_checking: "جارٍ التحقق من الحيوية…",
  liveness_failed: "فشل اختبار الحيوية - ابق ثابتًا أمام الكاميرا وحاول مجددًا.",
  embedding_computing: "جارٍ حساب البصمة محليًا…",
  face_capture_note: "تم التقاط الوجه (يُخزَّن كتضمين رقمي فقط، وليس صورة).",
  model_missing_error: "نموذج الوجه غير مضمّن (/models/face_embedding.onnx مفقود). يمكن تسجيل بصمة الإصبع بدلًا من ذلك.",
  touch_reader: "المس قارئ البصمة…",
  fp_capture_note: "تم تسجيل بصمة الإصبع.",
  admin_token_title: "رمز الإدارة",
  admin_token_placeholder: "ADMIN_TOKEN من ملف .env",
  admin_token_hint: "يُحفظ في sessionStorage فقط - لا يُكتب على القرص ولا على السلسلة.",
  save: "حفظ",
  audit_title: "تدقيق العبث",
  verify_chain: "تحقق من سلسلة التجزئة",
  chain_ok: "السلسلة سليمة - تم التحقق من {n} مدخلات.",
  chain_tampered: "تم العبث عند المعرّف {id} (تم فحص {n}).",
  proof_title: "مدقق إثبات Merkle",
  get_proof: "احصل على الإثبات",
  proof_ok: "الإثبات يطابق الجذر",
  proof_failed: "فشل الإثبات",
  proof_root: "الجذر",
  proof_leaf: "الورقة",
  proof_siblings: "الأشقاء",
  anchors_title: "مراسٍ على السلسلة",
  refresh: "تحديث",
  chain_contract: "السلسلة {chain} · العقد {address}",
  not_deployed: "(لم يُنشر بعد)",
  no_anchors: "لا توجد مراسٍ بعد.",
  presence_title: "لوحة الحضور المباشرة",
  waiting_punches: "بانتظار التسجيلات…",
  export_title: "تصدير",
  export_csv: "CSV الحضور",
  export_hint: "نقطة CSV تتطلب رمز Bearer - استخدم الخادم مباشرة أو عميلًا يرسل الترويسة.",
  login_title: "تسجيل الدخول",
  login_email: "البريد الإلكتروني",
  login_password: "كلمة المرور",
  login_button: "دخول",
  sso_button: "الدخول عبر SSO",
  settings_title: "إعدادات المنصة",
  org_mode: "نمط المؤسسة",
  org_corporate: "شركة / مصنع",
  org_academic: "أكاديمي / تدريب",
  sso_section: "الدخول الموحد Casdoor",
  sso_enabled: "مفعّل",
  sso_issuer: "عنوان المُصدر (الشبكة المحلية)",
  sso_client_id: "معرّف العميل",
  sso_client_secret: "سر العميل",
  sso_redirect_uri: "عنوان إعادة التوجيه",
  test_sso: "اختبار اكتشاف OIDC",
  erp_section: "ربط ERP (Dolibarr / Odoo)",
  erp_url: "عنوان الشبكة المحلية",
  erp_api_key: "مفتاح API / كلمة المرور",
  erp_db: "قاعدة بيانات Odoo",
  erp_login: "مستخدم ERP",
  test_erp: "اختبار الاتصال",
  import_employees: "استيراد الموظفين",
  save_settings: "حفظ الإعدادات",
  queued_offline: "في قائمة الانتظار دون اتصال",
};

const DICTIONARIES: Record<Lang, Dict> = { en, fr, ar };

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  let text = DICTIONARIES[lang][key] ?? DICTIONARIES.en[key] ?? key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.replace(`{${name}}`, String(value));
    }
  }
  return text;
}

export function direction(lang: Lang): "rtl" | "ltr" {
  return lang === "ar" ? "rtl" : "ltr";
}

const STORAGE_KEY = "vexel-lang";
const listeners = new Set<() => void>();

function initialLang(): Lang {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_KEY) : null;
  return stored === "fr" || stored === "ar" ? stored : "en";
}

let current: Lang = initialLang();

function applyDocument(lang: Lang): void {
  if (typeof document === "undefined") return;
  document.documentElement.lang = lang;
  document.documentElement.dir = direction(lang);
}

applyDocument(current);

export function getLang(): Lang {
  return current;
}

export function setLang(lang: Lang): void {
  current = lang;
  localStorage.setItem(STORAGE_KEY, lang);
  applyDocument(lang);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Hook: [lang, t] with automatic re-render on language change. */
export function useLang(): [Lang, (key: string, vars?: Record<string, string | number>) => string] {
  const lang = useSyncExternalStore(subscribe, getLang);
  return [lang, (key, vars) => translate(lang, key, vars)];
}
