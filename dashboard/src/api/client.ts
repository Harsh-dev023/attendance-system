import { useAuth } from "../stores/auth";

export class ApiError extends Error {
  constructor(public status: number, message: string, public details?: unknown) {
    super(message);
  }
}

/** Thrown when the backend can't be reached at all (offline, server down). */
export class NetworkError extends Error {
  constructor() {
    super("Can't reach the server. Check the connection and try again.");
  }
}

let refreshing: Promise<boolean> | null = null;

/** Gets a new access token from the httpOnly refresh cookie. Concurrent callers share one request. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" })
    .then(async (res) => {
      if (!res.ok) return false;
      const t: TokenOut = await res.json();
      useAuth.getState().setSession(t.access_token, t.user);
      return true;
    })
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

async function request<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const token = useAuth.getState().token;
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { ...init, headers, credentials: "same-origin" });
  } catch {
    throw new NetworkError();
  }
  if (res.status === 401 && token && !retried) {
    if (await refreshSession()) return request<T>(path, init, true);
    useAuth.getState().clear();
  }
  if (!res.ok) {
    let detail: any = res.statusText;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not JSON */
    }
    const msg =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: any) => `${(d.loc ?? []).slice(-1)[0] ?? ""}: ${d.msg}`).join("; ")
          : detail?.message ?? `Request failed (${res.status})`;
    throw new ApiError(res.status, msg, detail);
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? res.json() : res.blob()) as Promise<T>;
}

export type Role = "admin" | "teacher" | "viewer" | "kiosk";
export interface User { id: number; username: string; role: Role; email: string | null; active: boolean; group_ids: number[] }
export interface TokenOut { access_token: string; expires_at: string; user: User }

export interface Group {
  id: number; name: string; kind: "class" | "department"; on_time_until: string; late_until: string;
  weekdays: string; member_count: number;
}
export interface Holiday { id: number; day: string; name: string }

export interface Person {
  id: number; name: string; employee_code: string; person_type: "student" | "staff"; department: string | null;
  group_id: number | null; group_name: string | null; active: boolean; consent_given: boolean;
  consent_by: string | null; consent_at: string | null; created_at: string; face_count: number;
}
export type PersonInput = {
  name: string; employee_code: string; person_type: "student" | "staff"; department?: string | null;
  group_id?: number | null; consent_given: boolean; consent_by?: string | null;
};
export interface Face { id: number; created_at: string; has_photo: boolean; quality: number | null }
export interface EnrollResult { person_id: number; name: string; faces_added: number; errors: string[]; warnings: string[] }
export interface ImportResult { created: number; updated: number; faces_added: number; errors: string[]; warnings: string[] }

export interface CameraStats {
  camera_fps?: number; processed_fps?: number; detect_ms?: number; embed_ms?: number; reconnects?: number;
  last_error?: string | null; resolution?: string | null; queued_events?: number; gallery_people?: number;
}
export interface Camera {
  id: number; name: string; location: string | null; source: string | null; role: "entry" | "exit" | "both";
  kind: "worker" | "kiosk"; match_threshold: number | null; api_key_prefix: string | null;
  stats: CameraStats | null; last_seen: string | null; online: boolean;
}
export type CameraInput = Pick<Camera, "name" | "role" | "kind"> &
  Partial<Pick<Camera, "location" | "source" | "match_threshold">>;

export type Status = "present" | "late" | "absent" | "excused" | "holiday" | "off" | "pending";
export interface AttendanceRow {
  person_id: number; name: string; employee_code: string; department: string | null; group: string | null;
  person_type: string; day: string; status: Status; check_in: string | null; check_out: string | null;
  hours: number | null; missing_check_out: boolean; camera: string | null; check_out_camera: string | null;
  confidence: number | null; source: "auto" | "manual" | null; note: string | null;
}
export interface LiveEvent {
  id: number; timestamp: string; person_id: number | null; name: string | null; camera: string | null;
  similarity: number; result: string; liveness: string | null;
}
export interface Summary {
  day: string; total_people: number; expected: number; present: number; late: number; absent: number;
  excused: number; pending: number; unknown_faces: number; liveness_flags: number;
  arrivals_by_hour: Record<string, number>; cameras_online: number; cameras_total: number;
}
export interface Rate { expected: number; present: number; late: number; absent: number; excused: number; rate: number | null }
export interface ReportSummary { overall: Rate; by_day: (Rate & { day: string })[]; by_group: (Rate & { group: string })[] }
export type Absentee = Rate & { person_id: number; name: string; employee_code: string; group: string | null };
export interface AuditEntry {
  id: number; timestamp: string; actor: string; source: string; action: string; person_id: number | null;
  person_name: string | null; day: string | null; old: Record<string, unknown> | null;
  new: Record<string, unknown> | null; reason: string | null;
}
export interface KioskReply {
  state: "scanning" | "adjust" | "verifying" | "challenge" | "recognized" | "already" | "unknown" | "spoof" | "error";
  message: string; name?: string | null; progress?: number; issues?: string[]; liveness?: string | null;
  box?: { x: number; y: number; w: number; h: number } | null;
}

const json = (body: unknown) => JSON.stringify(body);
const qs = (params: Record<string, string | number | null | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  login: (username: string, password: string) =>
    request<TokenOut>("/auth/login", { method: "POST", body: json({ username, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  logoutEverywhere: () => request<void>("/auth/logout-everywhere", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/auth/password", { method: "POST", body: json({ current_password, new_password }) }),

  users: () => request<User[]>("/users"),
  createUser: (u: { username: string; password: string; role: Role; email?: string | null; group_ids: number[] }) =>
    request<User>("/users", { method: "POST", body: json(u) }),
  updateUser: (id: number, u: Partial<{ password: string; role: Role; email: string | null; active: boolean; group_ids: number[] }>) =>
    request<User>(`/users/${id}`, { method: "PATCH", body: json(u) }),
  deleteUser: (id: number) => request<void>(`/users/${id}`, { method: "DELETE" }),

  groups: () => request<Group[]>("/groups"),
  createGroup: (g: Omit<Group, "id" | "member_count">) => request<Group>("/groups", { method: "POST", body: json(g) }),
  updateGroup: (id: number, g: Omit<Group, "id" | "member_count">) =>
    request<Group>(`/groups/${id}`, { method: "PATCH", body: json(g) }),
  deleteGroup: (id: number) => request<void>(`/groups/${id}`, { method: "DELETE" }),
  holidays: () => request<Holiday[]>("/holidays"),
  createHoliday: (h: { day: string; name: string }) => request<Holiday>("/holidays", { method: "POST", body: json(h) }),
  deleteHoliday: (id: number) => request<void>(`/holidays/${id}`, { method: "DELETE" }),

  persons: (search = "", groupId?: number | null) => request<Person[]>(`/persons${qs({ search, group_id: groupId })}`),
  createPerson: (p: PersonInput) => request<Person>("/persons", { method: "POST", body: json(p) }),
  updatePerson: (id: number, p: Partial<PersonInput & { active: boolean }>) =>
    request<Person>(`/persons/${id}`, { method: "PATCH", body: json(p) }),
  deletePerson: (id: number) => request<void>(`/persons/${id}`, { method: "DELETE" }),
  exportPerson: (id: number) => request<Blob>(`/persons/${id}/export`),
  faces: (id: number) => request<Face[]>(`/persons/${id}/faces`),
  uploadFaces: (id: number, files: Blob[]) => {
    const fd = new FormData();
    files.forEach((f, i) => fd.append("photos", f, f instanceof File ? f.name : `capture_${i}.jpg`));
    return request<EnrollResult>(`/persons/${id}/faces`, { method: "POST", body: fd });
  },
  facePhoto: (pid: number, fid: number) => request<Blob>(`/persons/${pid}/faces/${fid}/photo`),
  deleteFace: (pid: number, fid: number) => request<void>(`/persons/${pid}/faces/${fid}`, { method: "DELETE" }),
  importPeople: (csv: File, photos: File[]) => {
    const fd = new FormData();
    fd.append("csv_file", csv);
    photos.forEach((p) => fd.append("photos", p));
    return request<ImportResult>("/persons/import", { method: "POST", body: fd });
  },

  summary: (day?: string) => request<Summary>(`/attendance/summary${qs({ day })}`),
  day: (day: string, groupId?: number | null) => request<AttendanceRow[]>(`/attendance/day${qs({ day, group_id: groupId })}`),
  events: (limit = 30) => request<LiveEvent[]>(`/attendance/events?limit=${limit}`),
  setManual: (m: { person_id: number; day: string; status: string; check_in?: string | null; check_out?: string | null; reason: string }) =>
    request<AttendanceRow>("/attendance/manual", { method: "PUT", body: json(m) }),
  clearRecord: (m: { person_id: number; day: string; reason: string }) =>
    request<void>("/attendance/clear", { method: "POST", body: json(m) }),

  reportSummary: (start: string, end: string, groupId?: number | null) =>
    request<ReportSummary>(`/reports/summary${qs({ start, end, group_id: groupId })}`),
  absentees: (start: string, end: string, below: number, groupId?: number | null) =>
    request<Absentee[]>(`/reports/absentees${qs({ start, end, below, group_id: groupId })}`),
  exportReport: (start: string, end: string, format: "csv" | "xlsx", groupId?: number | null) =>
    request<Blob>(`/reports/export${qs({ start, end, format, group_id: groupId })}`),
  registerPdf: (month: string, groupId?: number | null) =>
    request<Blob>(`/reports/register.pdf${qs({ month, group_id: groupId })}`),
  audit: (f: { person_id?: number; source?: string; action?: string; start?: string; end?: string; limit?: number }) =>
    request<AuditEntry[]>(`/audit${qs(f)}`),

  cameras: () => request<Camera[]>("/cameras"),
  createCamera: (c: CameraInput) => request<Camera>("/cameras", { method: "POST", body: json(c) }),
  updateCamera: (id: number, c: CameraInput) => request<Camera>(`/cameras/${id}`, { method: "PATCH", body: json(c) }),
  deleteCamera: (id: number) => request<void>(`/cameras/${id}`, { method: "DELETE" }),
  issueCameraKey: (id: number) => request<{ camera_id: number; api_key: string }>(`/cameras/${id}/key`, { method: "POST" }),
  revokeCameraKey: (id: number) => request<void>(`/cameras/${id}/key`, { method: "DELETE" }),

  kioskFrame: (camera: string, session: string, image: Blob) => {
    const fd = new FormData();
    fd.append("camera_name", camera);
    fd.append("session_id", session);
    fd.append("image", image, "frame.jpg");
    return request<KioskReply>("/kiosk/frame", { method: "POST", body: fd });
  },
};
