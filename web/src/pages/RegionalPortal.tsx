import { EmptyState } from "../components/EmptyState";

/** Regional portal shell page (public baseline + private aggregation). */
export function RegionalPortal() {
  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Regional portal</h1>
        <p>
          Regional observatory views for researchers and administrative users
          across Saskatchewan and the Canadian Prairies.
        </p>
      </header>
      <EmptyState
        title="Regional features are not built yet"
        description="Regional intelligence will combine licensed public datasets with consent-gated, privacy-suppressed aggregates. No regional numbers exist yet, so none are shown."
        upcoming={[
          { phase: "P09", title: "Regional public baseline", description: "Configured-region view with public datasets, coverage and freshness." },
          { phase: "P10", title: "Regional private aggregation", description: "Consent-gated aggregates with suppression and transparent simulation." },
        ]}
      />
    </div>
  );
}
