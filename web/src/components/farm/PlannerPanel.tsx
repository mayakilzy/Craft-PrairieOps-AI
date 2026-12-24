import { useCallback, useState } from "react";

import { ApiError, apiGet, apiSend } from "../../api/client";
import { useApi } from "../../hooks/useApi";
import { ErrorState } from "../ErrorState";
import { LoadingState } from "../LoadingState";

/** P04 harvest constraint planner panel: generate a plan from live farm
 * data, inspect the schedule, unmet work with reasons, solver metadata
 * and honest provenance (unknown constraints block execution readiness),
 * and fork a replan candidate after a disruption with a diff against the
 * original plan. No automatic approval or booking. */

interface Assignment {
  task_id: string;
  field_ref: string;
  slot: number;
  slot_start: string;
  slot_end: string;
  machine_id: string;
  operator_id: string;
  area_ac: number;
}

interface Unmet {
  task_id: string;
  unmet_ac: number;
  reasons: string[];
}

interface Totals {
  fulfilled_ac: number;
  unmet_ac: number;
  weighted_fulfilled_ac: number;
  by_task_ac: Record<string, number>;
}

interface PlanDetail {
  id: string;
  snapshot_id: string;
  plan_type: string;
  status: string;
  created_at: string;
  parent_plan_id: string | null;
  outdated: boolean;
  outdated_reasons: string[];
  case_id: string | null;
  source: string;
  totals: Totals;
  objective: { weighted_fulfilled_ac: number; soft_cost: number | null };
  solver: {
    name: string;
    version: number;
    status: string;
    iterations: number;
    moves_evaluated: number;
    time_limit_s: number;
    elapsed_ms: number;
    improved_over_baseline: boolean;
    optimality_claimed: boolean;
  };
  verification: {
    verified: boolean;
    violations: { code: string; detail: Record<string, unknown> }[];
  };
  execution_ready: boolean;
  blocking: string[];
  unknowns: string[];
  horizon: { start: string; end: string; slot_minutes: number; slot_count: number };
  signals_mode: string | null;
  assignments: Assignment[];
  unmet: Unmet[];
  assumptions: Record<string, unknown>;
  baseline_summary: { totals: Totals; objective: { weighted_fulfilled_ac: number } };
  diff: PlanDiff | null;
}

interface PlanDiff {
  added: Assignment[];
  removed: Assignment[];
  reassigned: {
    task_id: string;
    slot: number;
    from: { machine_id: string; operator_id: string; area_ac: number };
    to: { machine_id: string; operator_id: string; area_ac: number };
  }[];
  fulfilled_ac: { previous: number; candidate: number };
  remaining_ac_by_task: Record<string, number>;
}

function statusBadgeClass(status: string): string {
  if (status === "OK") return "badge badge-ok";
  if (status === "PARTIAL") return "badge badge-warn";
  return "badge badge-error";
}

function fmt(ts: string | null | undefined): string {
  if (!ts) return "—";
  return ts.replace("T", " ").replace("Z", " UTC").slice(0, 16);
}

export function PlannerPanel({
  canManage,
}: {
  canManage: boolean;
}) {
  const plans = useApi<{ items: PlanDetail[] }>("/api/v1/plans");
  const [selected, setSelected] = useState<PlanDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // generate form
  const [horizonHours, setHorizonHours] = useState("4");
  const [slotMinutes, setSlotMinutes] = useState("60");
  const [travelSetup, setTravelSetup] = useState("0");
  const [yieldPerAcre, setYieldPerAcre] = useState("");

  // replan form
  const [outageMachine, setOutageMachine] = useState("");
  const [outageSlots, setOutageSlots] = useState("1,2");
  const [performedTask, setPerformedTask] = useState("");
  const [performedAc, setPerformedAc] = useState("");

  const machines = Array.from(
    new Map(
      (selected?.assignments ?? []).map((a) => [a.machine_id, a.machine_id]),
    ).keys(),
  );

  const reload = useCallback(() => plans.reload(), [plans]);

  async function run(action: () => Promise<void>, okNotice: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(okNotice);
      plans.reload();
    } catch (e) {
      setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  function generate() {
    return run(async () => {
      const body: Record<string, unknown> = {
        source: "FARM_DATA",
        horizon_hours: Number(horizonHours) || 4,
        slot_minutes: Number(slotMinutes) || 60,
      };
      if (travelSetup.trim() !== "") body.travel_setup_minutes = Number(travelSetup);
      if (yieldPerAcre.trim() !== "") body.yield_t_per_ac = Number(yieldPerAcre);
      const plan = await apiSend<PlanDetail>("/api/v1/plans/generate", "POST", body);
      setSelected(plan);
    }, "Plan candidate generated (nothing is approved or booked automatically).");
  }

  function replan() {
    if (!selected) return;
    const changes: Record<string, unknown> = {};
    if (outageMachine && outageSlots.trim()) {
      changes.machine_outages = [
        {
          machine_id: outageMachine,
          slots: outageSlots
            .split(",")
            .map((s) => Number(s.trim()))
            .filter((n) => Number.isInteger(n) && n >= 0),
        },
      ];
    }
    if (performedTask && performedAc.trim()) {
      changes.performed_ac = { [performedTask]: Number(performedAc) };
    }
    if (!Object.keys(changes).length) {
      setError(
        "Enter a machine outage or recorded performed acreage before replanning.",
      );
      return;
    }
    return run(async () => {
      const plan = await apiSend<PlanDetail>(
        `/api/v1/plans/${selected.id}/replan`,
        "POST",
        changes,
      );
      setSelected(plan);
    }, "Replan candidate generated — compare the diff below.");
  }

  if (plans.loading && !plans.data) return <LoadingState label="Loading plans…" />;
  if (plans.error) return <ErrorState message={plans.error} onRetry={plans.reload} />;

  const items = plans.data?.items ?? [];

  return (
    <section className="card" aria-labelledby="planner-heading">
      <h2 id="planner-heading">Harvest constraint planner</h2>
      <p className="muted">
        Turns resources, remaining work and P03-confirmed eligible windows
        into a feasible, explainable schedule. Verified hard constraints,
        honest unmet reasons; unknown inputs (travel, storage, yield) block
        execution readiness — they never silently grant capacity. Scheduling
        permission comes only from effectively execution-eligible confirmed
        windows (current signals mode: {selected?.signals_mode ?? "—"}).
      </p>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="form-ok" role="status">
          {notice}
        </p>
      )}

      {canManage && (
        <div className="planner-form">
          <h3>Generate a plan</h3>
          <p className="muted">
            The horizon defaults to your resources' next available window
            (seeded demo: 2027-09-15 14:00–18:00 UTC). Confirm eligible
            windows in Weather / crop first.
          </p>
          <div className="grid-2">
            <label>
              Horizon hours
              <input
                type="number"
                min={1}
                max={48}
                value={horizonHours}
                onChange={(e) => setHorizonHours(e.target.value)}
              />
            </label>
            <label>
              Slot minutes
              <input
                type="number"
                min={15}
                max={240}
                step={15}
                value={slotMinutes}
                onChange={(e) => setSlotMinutes(e.target.value)}
              />
            </label>
            <label>
              Travel/setup minutes per slot (0 = explicit zero)
              <input
                type="number"
                min={0}
                value={travelSetup}
                onChange={(e) => setTravelSetup(e.target.value)}
              />
            </label>
            <label>
              Yield tonnes/acre (optional; needed for storage checks)
              <input
                type="number"
                min={0}
                step="0.01"
                placeholder="unmodeled"
                value={yieldPerAcre}
                onChange={(e) => setYieldPerAcre(e.target.value)}
              />
            </label>
          </div>
          <p className="button-row">
            <button onClick={generate} disabled={busy}>
              {busy ? "Planning…" : "Generate plan"}
            </button>
          </p>
        </div>
      )}

      <h3>Plan candidates</h3>
      {items.length === 0 ? (
        <p className="muted">No plans yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Created</th>
                <th>Type</th>
                <th>Status</th>
                <th>Fulfilled / unmet (ac)</th>
                <th>Solver</th>
                <th>Outdated</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.id} className={selected?.id === p.id ? "row-selected" : ""}>
                  <td>{fmt(p.created_at)}</td>
                  <td>{p.plan_type}</td>
                  <td>
                    <span className={statusBadgeClass(p.status)}>{p.status}</span>
                  </td>
                  <td>
                    {p.totals.fulfilled_ac} / {p.totals.unmet_ac}
                  </td>
                  <td>
                    {p.solver.name.split("+")[1] ?? p.solver.name} ({p.solver.status})
                  </td>
                  <td>
                    {p.outdated ? (
                      <span className="badge badge-error">OUTDATED</span>
                    ) : (
                      <span className="badge badge-ok">current</span>
                    )}
                  </td>
                  <td>
                    <button
                      className="small"
                      onClick={() =>
                        apiGet<PlanDetail>(`/api/v1/plans/${p.id}`)
                          .then(setSelected)
                          .catch(() => setError("Could not load the plan detail."))
                      }
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="plan-detail">
          <h3>
            Plan {selected.id.slice(0, 12)}…{" "}
            <span className={statusBadgeClass(selected.status)}>{selected.status}</span>{" "}
            {selected.execution_ready ? (
              <span className="badge badge-ok">EXECUTION-READY</span>
            ) : (
              <span className="badge badge-warn">NOT EXECUTION-READY</span>
            )}
          </h3>

          {selected.outdated && (
            <p className="form-error" role="alert">
              Outdated: {selected.outdated_reasons.join("; ") || "superseded"} — generate
              a replan candidate.
            </p>
          )}

          <div className="grid-2">
            <div>
              <h4>Totals</h4>
              <ul className="plain-list">
                <li>
                  Fulfilled: <strong>{selected.totals.fulfilled_ac} ac</strong> of{" "}
                  {selected.totals.fulfilled_ac + selected.totals.unmet_ac} ac
                </li>
                <li>
                  Unmet: <strong>{selected.totals.unmet_ac} ac</strong>
                </li>
                <li>
                  Weighted fulfilled: {selected.objective.weighted_fulfilled_ac}{" "}
                  (baseline {selected.baseline_summary.objective.weighted_fulfilled_ac})
                </li>
                <li>
                  Horizon: {fmt(selected.horizon.start)} → {fmt(selected.horizon.end)} (
                  {selected.horizon.slot_count} × {selected.horizon.slot_minutes} min)
                </li>
              </ul>
            </div>
            <div>
              <h4>Solver (transparent, bounded)</h4>
              <ul className="plain-list">
                <li>
                  {selected.solver.name} v{selected.solver.version} —{" "}
                  {selected.solver.status} after {selected.solver.iterations} iterations
                  ({selected.solver.elapsed_ms} ms, limit {selected.solver.time_limit_s} s)
                </li>
                <li>
                  {selected.solver.improved_over_baseline
                    ? "Improved over the greedy baseline."
                    : "Greedy baseline already reached this result."}
                </li>
                <li>
                  Independently verified:{" "}
                  {selected.verification.verified ? "yes" : "NO — do not use"}; optimality
                  claimed: {selected.solver.optimality_claimed ? "yes" : "no"}
                </li>
              </ul>
            </div>
          </div>

          {!selected.execution_ready && selected.blocking.length > 0 && (
            <p className="muted">
              Blocking execution readiness: {selected.blocking.join(", ")}
            </p>
          )}

          <h4>Schedule</h4>
          {selected.assignments.length === 0 ? (
            <p className="muted">
              No feasible assignments — see the unmet reasons below.
            </p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Slot</th>
                    <th>Time (UTC)</th>
                    <th>Task / field</th>
                    <th>Machine</th>
                    <th>Operator</th>
                    <th>Area (ac)</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.assignments.map((a) => (
                    <tr key={`${a.task_id}-${a.slot}-${a.machine_id}`}>
                      <td>{a.slot}</td>
                      <td>
                        {fmt(a.slot_start)}–{a.slot_end.slice(11, 16)}
                      </td>
                      <td>
                        {a.task_id} ({a.field_ref})
                      </td>
                      <td>{a.machine_id}</td>
                      <td>{a.operator_id}</td>
                      <td>{a.area_ac}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {selected.unmet.length > 0 && (
            <>
              <h4>Unmet work and reasons</h4>
              <ul className="plain-list">
                {selected.unmet.map((u) => (
                  <li key={u.task_id}>
                    <strong>{u.task_id}</strong>: {u.unmet_ac} ac unmet —{" "}
                    {u.reasons.join(", ")}
                  </li>
                ))}
              </ul>
            </>
          )}

          {canManage && (
            <div className="planner-form">
              <h4>Replan after a disruption</h4>
              <p className="muted">
                Forks the immutable snapshot with typed changes; recorded
                performed acreage is never scheduled again.
              </p>
              <div className="grid-2">
                <label>
                  Machine outage (machine, slots)
                  <select
                    value={outageMachine}
                    onChange={(e) => setOutageMachine(e.target.value)}
                  >
                    <option value="">—</option>
                    {machines.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    placeholder="slots, e.g. 1,2"
                    value={outageSlots}
                    onChange={(e) => setOutageSlots(e.target.value)}
                  />
                </label>
                <label>
                  Recorded performed acreage (task, acres)
                  <select
                    value={performedTask}
                    onChange={(e) => setPerformedTask(e.target.value)}
                  >
                    <option value="">—</option>
                    {Object.keys(selected.totals.by_task_ac).map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    placeholder="ac performed"
                    value={performedAc}
                    onChange={(e) => setPerformedAc(e.target.value)}
                  />
                </label>
              </div>
              <p className="button-row">
                <button onClick={replan} disabled={busy || selected.outdated === undefined}>
                  {busy ? "Replanning…" : "Generate replan candidate"}
                </button>
              </p>
            </div>
          )}

          {selected.diff && (
            <div className="plan-diff">
              <h4>Replan diff vs the original plan</h4>
              <p className="muted">
                Fulfilled: {selected.diff.fulfilled_ac.previous} ac →{" "}
                {selected.diff.fulfilled_ac.candidate} ac; remaining after the
                candidate:{" "}
                {Object.entries(selected.diff.remaining_ac_by_task)
                  .map(([t, ac]) => `${t} ${ac} ac`)
                  .join(", ") || "none"}
              </p>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Change</th>
                      <th>Task</th>
                      <th>Slot</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selected.diff.added.map((a) => (
                      <tr key={`add-${a.task_id}-${a.slot}`}>
                        <td>
                          <span className="badge badge-ok">added</span>
                        </td>
                        <td>{a.task_id}</td>
                        <td>{a.slot}</td>
                        <td>
                          {a.machine_id}/{a.operator_id} — {a.area_ac} ac
                        </td>
                      </tr>
                    ))}
                    {selected.diff.removed.map((a) => (
                      <tr key={`rem-${a.task_id}-${a.slot}`}>
                        <td>
                          <span className="badge badge-error">removed</span>
                        </td>
                        <td>{a.task_id}</td>
                        <td>{a.slot}</td>
                        <td>
                          {a.machine_id}/{a.operator_id} — {a.area_ac} ac
                        </td>
                      </tr>
                    ))}
                    {selected.diff.reassigned.map((r) => (
                      <tr key={`re-${r.task_id}-${r.slot}`}>
                        <td>
                          <span className="badge badge-warn">reassigned</span>
                        </td>
                        <td>{r.task_id}</td>
                        <td>{r.slot}</td>
                        <td>
                          {r.from.machine_id}/{r.from.operator_id} ({r.from.area_ac} ac) →{" "}
                          {r.to.machine_id}/{r.to.operator_id} ({r.to.area_ac} ac)
                        </td>
                      </tr>
                    ))}
                    {selected.diff.added.length +
                      selected.diff.removed.length +
                      selected.diff.reassigned.length ===
                      0 && (
                      <tr>
                        <td colSpan={4}>No assignment changes.</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
      <p className="muted">
        <button className="small" onClick={reload}>
          Refresh
        </button>{" "}
        Plans are candidates only — approval, economics and booking are
        separate later phases (P05).
      </p>
    </section>
  );
}
