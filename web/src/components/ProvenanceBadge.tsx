import type { Provenance } from "../api/types";

/** Data-origin label on every displayed record (SYNTHETIC/PUBLIC/CONSENTED/DERIVED). */
export function ProvenanceBadge({ provenance }: { provenance: Provenance }) {
  return (
    <span
      className={`badge badge-origin badge-origin-${provenance.origin.toLowerCase()}`}
      title={
        provenance.source
          ? `Origin ${provenance.origin} · source ${provenance.source}`
          : `Origin ${provenance.origin}`
      }
    >
      {provenance.origin}
    </span>
  );
}
