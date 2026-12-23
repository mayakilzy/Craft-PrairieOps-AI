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

export interface AreaDetail {
  declared_area_ac: number;
  computed_area_ac: number;
  difference_ac: number;
  difference_pct: number;
  tolerance_pct: number;
  status: "WITHIN_TOLERANCE" | "REVIEW_REQUIRED";
}

export interface ReadinessRecord {
  status: "READY" | "NOT_READY" | "UNKNOWN" | string;
  observed_at: string;
  moisture_pct: number | null;
  notes: string | null;
  source: string;
  recorded_at: string;
}

export interface FieldItem {
  id: string;
  ref: string;
  name: string;
  crop: string;
  declared_area_ac: number;
  area_source: string;
  area_detail: AreaDetail | null;
  state: "ACTIVE" | "ARCHIVED" | string;
  state_version: number;
  readiness: ReadinessRecord | null;
  overlap_with: string[];
  /** False for geometry-free (CSV tabular) fields. */
  has_geometry: boolean;
  owner_org: { ref: string; name: string; type: string };
  season: { ref: string; year: number };
  geometry: GeoJSONGeometry;
  provenance: Provenance;
}

export interface GeoJSONGeometry {
  type: "Polygon" | "MultiPolygon" | string;
  coordinates: unknown;
}

export interface FieldsResponse {
  items: FieldItem[];
  meta: { count: number; origin: string; source: string; notice: string };
}

// ---- P02: farm digital twin ------------------------------------------------

export interface SeasonItem {
  ref: string;
  year: number;
  scope: "OWN" | "SHARED_DEMO" | string;
  start_at: string | null;
  end_at: string | null;
  field_count: number;
}

export interface MachineItem {
  id: string;
  ref: string;
  name: string;
  equipment_type: string;
  capabilities: string[];
  rate_ac_per_h: number;
  rate_unit: string;
  status: string;
  state_version: number;
  provenance: Provenance;
}

export interface OperatorItem {
  id: string;
  ref: string;
  name: string;
  capabilities: string[];
  max_scheduled_hours: number;
  hours_unit: string;
  status: string;
  state_version: number;
  provenance: Provenance;
}

export interface AvailabilityItem {
  id: string;
  resource_type: "MACHINE" | "OPERATOR" | string;
  resource_ref: string;
  start_at: string;
  end_at: string;
  status: string;
  cause: string | null;
  source: string;
  state_version: number;
}

export interface StorageItem {
  id: string;
  ref: string;
  kind: "STORAGE" | "TRANSPORT" | string;
  name: string;
  capacity_tonnes: number;
  capacity_unit: string;
  status: string;
  assumptions: string | null;
  state_version: number;
}

export interface TaskItem {
  id: string;
  ref: string;
  field_ref: string;
  operation: string;
  required_area_ac: number;
  remaining_area_ac: number;
  area_unit: string;
  readiness: string;
  window_start_at: string | null;
  window_end_at: string | null;
  required_capability: string;
  priority: number;
  status: string;
  state_version: number;
  provenance: Provenance;
}

export interface SeasonAcreage {
  season_ref: string;
  year: number;
  fields: number;
  declared_total_ac: number;
  computed_total_ac: number;
  review_count: number;
}

export interface FarmSummary {
  org_ref: string;
  display_timezone: string;
  acreage: {
    declared_total_ac: number;
    computed_total_ac: number;
    review_count: number;
    area_unit: string;
    by_season: SeasonAcreage[];
    overlap_unresolved: boolean;
    counting_note: string;
  };
  fields: {
    active: number;
    archived: number;
    overlap_pairs: { fields: string[]; message: string }[];
  };
  assets: {
    machines: number;
    machines_active: number;
    operators: number;
    storage: number;
    storage_capacity_tonnes: number;
  };
  tasks: {
    pending: number;
    in_progress: number;
    done: number;
    remaining_area_ac: number;
  };
  freshness: { latest_ingested_at: string | null; source: string };
}

export interface ImportRowIssue {
  row: number | null;
  field: string;
  message: string;
}

export interface ImportDuplicate {
  row: number | null;
  ref: string;
  reason: string;
}

export interface ImportWarning {
  row: number | null;
  ref: string;
  message: string;
}

export interface ImportPreviewResponse {
  source_hash: string;
  parsed: number;
  valid_count: number;
  invalid: ImportRowIssue[];
  duplicates: ImportDuplicate[];
  warnings: ImportWarning[];
  repeat_source: boolean;
  record_type: string | null;
  writes: number;
  notice: string;
}

export interface ImportCommitResponse {
  created: number;
  rows: { ref: string; result: string }[];
  invalid: ImportRowIssue[];
  duplicates: ImportDuplicate[];
  warnings: ImportWarning[];
  source_hash: string;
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
