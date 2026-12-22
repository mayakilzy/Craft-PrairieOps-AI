import { EmptyState } from "../components/EmptyState";

/** Robotics sandbox shell page (planned P12; safe simulation only). */
export function RoboticsLab() {
  return (
    <div className="portal">
      <header className="portal-head">
        <h1>IoT / Robotics lab</h1>
        <p>
          Safe, educational telemetry simulation and mission sandbox. This
          platform never sends commands to real machines.
        </p>
      </header>
      <EmptyState
        title="Robotics features are not built yet"
        description="The lab will provide a device registry, a deterministic telemetry simulator and a non-actuating mission sandbox. No device integrations are connected in this phase."
        upcoming={[
          { phase: "P12", title: "Robotics sandbox", description: "Simulated devices, telemetry ingest with validation, and mission sandbox — simulation only, no external actuation." },
        ]}
      />
    </div>
  );
}
