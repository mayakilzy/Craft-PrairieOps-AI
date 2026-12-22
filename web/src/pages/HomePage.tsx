import { ApiStatusCard } from "../components/ApiStatusCard";

/** Home: orientation, honest scope statement, live system status. */
export function HomePage() {
  return (
    <div className="portal">
      <header className="portal-head">
        <h1>Craft PrairieOps AI</h1>
        <p>
          An agricultural intelligence platform under staged construction for
          Saskatchewan farm, industrial and regional users. This is the P00
          walking skeleton: a real web + API + database stack with seeded
          synthetic demo data, health checks and the three portal shells.
        </p>
      </header>
      <ApiStatusCard />
      <section className="card" aria-labelledby="scope-heading">
        <h2 id="scope-heading">What is real in this phase</h2>
        <ul className="plain-list">
          <li>FastAPI backend with health and readiness probes, structured errors and correlation ids.</li>
          <li>SQLAlchemy + Alembic migrations and an idempotent demo seed from the master-plan fixture.</li>
          <li>Three portal shells with honest empty states; nothing pretends to be finished.</li>
          <li>Demo persona selector and demo reset — both confined to the isolated demo environment.</li>
        </ul>
        <h3 className="h-small">Not yet real</h3>
        <ul className="plain-list">
          <li>Authentication, tenant scoping and consent (P01).</li>
          <li>All farm, industrial and regional analytics (P02–P10).</li>
          <li>Copilot, robotics telemetry and external integrations (P11–P12).</li>
        </ul>
      </section>
    </div>
  );
}
