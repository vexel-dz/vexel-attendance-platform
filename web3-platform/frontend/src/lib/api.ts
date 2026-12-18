// Typed client for the local Axum backend. Same-origin only - every URL is
// relative, so nothing ever leaves the LAN.

export type Employee = {
  id: number;
  code: string;
  full_name: string;
  department: string | null;
  is_active: boolean;
  has_face: boolean;
  has_webauthn: boolean;
};

export type PunchReceipt = {
  ok: boolean;
  punch_id: number;
  employee: string;
  direction: "in" | "out";
  at: string;
  receipt_hash: string;
};

export type TodayPunch = {
  id: number;
  code: string;
  full_name: string;
  direction: string;
  at: string;
  worked_seconds: number | null;
};

export type EnrollBody = {
  code: string;
  full_name: string;
  department?: string;
  face_embedding?: number[];
  webauthn_credential?: string;
  fingerprint_template?: string;
};

export type AuditVerify = { ok: boolean; checked: number; first_bad_id: number | null };
export type MerkleProof = {
  index: number;
  leaf: string;
  root: string;
  proof: { sibling: string; left: boolean }[];
  verified: boolean;
};
export type Anchor = {
  id: number;
  merkle_root: string;
  leaf_count: number;
  last_audit_id: number;
  tx_hash: string | null;
  anchored_at: string;
};

const ADMIN_TOKEN_KEY = "vexel-admin-token";

export function adminToken(): string {
  return sessionStorage.getItem(ADMIN_TOKEN_KEY) ?? "";
}

export function setAdminToken(token: string): void {
  sessionStorage.setItem(ADMIN_TOKEN_KEY, token);
}

async function request<T>(path: string, init: RequestInit = {}, withAdmin = false): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (withAdmin) headers.Authorization = `Bearer ${adminToken()}`;
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
  return (await response.json()) as T;
}

export const api = {
  health: () => request<{ status: string; service: string }>("/api/health"),
  employees: () => request<{ employees: Employee[] }>("/api/employees"),
  enroll: (body: EnrollBody) =>
    request<{ ok: boolean; id: number; code: string }>("/api/employees", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  punch: (employee_code: string, direction?: "in" | "out") =>
    request<PunchReceipt>("/api/attendance/punch", {
      method: "POST",
      body: JSON.stringify({ employee_code, direction }),
    }),
  today: () => request<{ punches: TodayPunch[] }>("/api/attendance/today"),
  auditVerify: () => request<AuditVerify>("/api/admin/audit/verify", {}, true),
  merkleProof: (index: number) =>
    request<MerkleProof>(`/api/admin/merkle/proof?index=${index}`, {}, true),
  anchors: () => request<{ anchors: Anchor[] }>("/api/admin/anchors", {}, true),
  contract: () => request<{ address: string; chain_id: number }>("/api/admin/contract", {}, true),
};
