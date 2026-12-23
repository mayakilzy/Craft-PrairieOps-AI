// Typed responses mirroring api/app handlers (single source of truth: the API).

export interface Health {
  status: "ok";
  app: string;
  version: string;
  env: string;
  demo_mode: boolean;
  uptime_seconds: number;
}

export interface Ready {
  status: "ready";
  version: string;
  env: string;
  database: { reachable: boolean; migrations: string; revision: string };
  seed: {
    seeded: boolean;
    demo: boolean;
    fixture?: string;
    seeded_at?: string;
    counts?: Record<string, number>;
  };
}

export interface Provenance {
  origin: "SYNTHETIC" | "PUBLIC" | "CONSENTED" | "DERIVED";
  source?: string;
  ingested_at?: string;
  demo?: boolean;
}

export interface FieldItem {
  id: string;
  ref: string;
  name: string;
  crop: string;
  declared_area_ac: number;
  area_source: string;
  owner_org: { ref: string; name: string; type: string };
  season: { ref: string; year: number };
  provenance: Provenance;
}

export interface FieldsResponse {
  items: FieldItem[];
  meta: { count: number; origin: string; source: string; notice: string };
}

export interface PersonaMembership {
  org_id: string;
  org_ref: string;
  org_name: string;
  org_type: "FARM" | "INDUSTRIAL" | "REGIONAL" | "SYSTEM";
  role: string;
}

export interface Persona {
  id: string;
  ref: string;
  display_name: string;
  memberships: PersonaMembership[];
}

export interface PersonasResponse {
  items: Persona[];
  meta: { origin: string; source: string; demo: boolean; notice: string };
}

// ---- P01: authentication & governance ------------------------------------

export interface Me {
  user: { ref: string; display_name: string };
  org: { ref: string; name: string; type: string };
  role: string;
  permissions: string[];
  memberships: {
    org_ref: string;
    org_name: string;
    org_type: string;
    role: string;
    active: boolean;
  }[];
  session_expires_at: string;
}

export interface LoginResponse {
  user: { ref: string; display_name: string };
  org: { ref: string; name: string; type: string };
  role: string;
  expires_at: string;
}

export interface ConsentGrantItem {
  id: string;
  owner_org: { ref: string; name: string };
  recipient_org: { ref: string; name: string } | null;
  purpose: string;
  /** Absent for inactive grants in the received listing — historical
   * metadata only (review-02 Task 2). */
  data_scope?: { field_refs: string[]; categories: string[] };
  effective_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  state_version: number;
  status: "ACTIVE" | "EXPIRED" | "REVOKED" | "PENDING";
  items?: { field_ref: string; name: string; crop: string; declared_area_ac: number }[];
  notice?: string;
}

export interface MemberItem {
  membership_id: string;
  user_ref: string;
  display_name: string;
  role: string;
  is_active: boolean;
}

export interface AuditItem {
  action: string;
  occurred_at: string;
  actor_user_ref: string | null;
  target_type: string | null;
  target_ref: string | null;
  correlation_id: string;
  details: Record<string, unknown>;
}

export interface DataRequestItem {
  id: string;
  kind: "EXPORT" | "DELETION";
  state: string;
  requested_at: string;
  note: string | null;
}
