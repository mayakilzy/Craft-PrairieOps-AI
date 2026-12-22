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
