/** Always-visible marker: this environment runs synthetic demo data. */
export function DemoBadge() {
  return (
    <span className="badge badge-demo" title="All records in this environment are SYNTHETIC demo data from the seed fixture.">
      SYNTHETIC · DEMO DATA
    </span>
  );
}
