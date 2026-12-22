import { EmptyState } from "../components/EmptyState";

/** Industrial portal shell page (service loop + industrial intelligence). */
export function IndustrialPortal() {
  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Industrial portal</h1>
        <p>
          Coordination and intelligence for equipment dealers, service
          providers and manufacturers operating across the Prairie region.
        </p>
      </header>
      <EmptyState
        title="Industrial features are not built yet"
        description="The industrial loop will connect farms and providers with scoped, consent-based service requests. Until then this page shows exactly what is planned and nothing that fakes it."
        upcoming={[
          { phase: "P07", title: "Industrial service loop", description: "Request/offer/accept/status lifecycle with consented, scoped sharing." },
          { phase: "P08", title: "Industrial intelligence", description: "Provider capacity, triage, service metrics and simulation-based equipment analysis." },
        ]}
      />
    </div>
  );
}
