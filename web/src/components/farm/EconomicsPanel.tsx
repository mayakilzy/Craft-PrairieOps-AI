import { useCallback, useEffect, useState } from "react";

import { ApiError, apiGet, apiSend } from "../../api/client";
import { useApi } from "../../hooks/useApi";
import { ErrorState } from "../ErrorState";
import { LoadingState } from "../LoadingState";

/** P05 economics and decision panel: a Decimal/cents CAD comparator for
 * one defined conditional loss event (expected loss, modeled advantage —
 * never an observed saving — break-even and sensitivity), immutable
 * what-if scenario branches, authorized version-specific plan approval
 * with explicit partial acknowledgment, and the actual-observation
 * ledger shown beside modeled totals. */

interface CompareResult {
  currency: string;
  baseline: { exposed_ac: string; incremental_service_cad: string; expected_loss_cad: string; total_cad: string };
  alternative: { exposed_ac: string; incremental_service_cad: string; expected_loss_cad: string; total_cad: string };
  modeled_advantage_cad: string;
  modeled_advantage_note: string;
  break_even: { break_even_probability: string | null; status: string; note: string };
  sensitivity: { event_probability: string; baseline_cad: string; alternative_cad: string; modeled_advantage_cad: string }[];
  assumptions: Record<string, string | string[]>;
}

interface PlanRow {
  id: string;
  version: number;
  status: string;
  plan_type: string;
  execution_ready: boolean;
  blocking: string[];
  outdated: boolean;
  totals: { fulfilled_ac: number; unmet_ac: number };
}

interface ScenarioRow {
  id: string;
  name: string;
  status: string;
  base_plan_id: string;
  created_at: string;
}

interface DecisionRow {
  id: string;
  plan_id: string;
  plan_version: number;
  status: string;
  partial: boolean;
  approved_at: string;
  rationale: string;
  withdraw_reason: string | null;
}

interface OutcomeRow {
  id: string;
  task_ref: string;
  completed_area_ac: number;
  hours: number | null;
  cost_cad: number | null;
  evidence_type: string;
  observed_at: string;
}

interface Ledger {
  items: OutcomeRow[];
  modeled: { fulfilled_ac: number; note: string } | null;
  observed_by_task_ac: Record<string, number>;
}

type Section = "comparator" | "scenarios" | "decisions" | "ledger";

export function EconomicsPanel({ canManage }: { canManage: boolean }) {
  const [section, setSection] = useState<Section>("comparator");

  return (
    <section className="stack-lg" aria-label="Economics and decisions">
      <div className="panel-note">
        <strong>Modeled economics, honest decisions.</strong> The comparator
        shows expected loss and modeled advantage for explicitly supplied
        assumptions — a modeled advantage is <em>never</em> an observed
        saving. Scenario branches never mutate live data; approvals need
        the exact current candidate and an authorized manager.
      </div>
      <nav className="tab-nav" aria-label="Economics sections">
        {(
          [
            ["comparator", "Cost comparator"],
            ["scenarios", "What-if scenarios"],
            ["decisions", "Approvals"],
            ["ledger", "Outcomes ledger"],
          ] as [Section, string][]
        ).map(([id, label]) => (
          <button key={id} className={section === id ? "active" : ""} onClick={() => setSection(id)}>
            {label}
          </button>
        ))}
      </nav>
      {section === "comparator" && <Comparator />}
      {section === "scenarios" && <Scenarios canManage={canManage} />}
      {section === "decisions" && <Decisions canManage={canManage} />}
      {section === "ledger" && <Ledger canManage={canManage} />}
    </section>
  );
}

function Comparator() {
  const [baselineExposed, setBaselineExposed] = useState("400");
  const [altExposed, setAltExposed] = useState("100");
  const [service, setService] = useState("3500");
  const [unitLoss, setUnitLoss] = useState("40");
  const [probability, setProbability] = useState("0.40");
  const [result, setResult] = useState<CompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const body = {
        baseline: { exposed_ac: Number(baselineExposed), incremental_service_cad: 0 },
        alternative: {
          exposed_ac: Number(altExposed),
          incremental_service_cad: Number(service),
        },
        assumed_conditional_loss_cad_per_ac: Number(unitLoss),
        event_probability: Number(probability),
        sensitivity_probabilities: [0, 0.1, 0.2, 0.3, 0.4, 0.5],
      };
      const res = await apiSend<CompareResult>("/api/v1/economics/compare", "POST", body);
      setResult(res);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The comparison failed.");
    } finally {
      setBusy(false);
    }
  }, [baselineExposed, altExposed, service, unitLoss, probability]);

  return (
    <div className="stack-md">
      <form
        className="grid-form"
        onSubmit={(e) => {
          e.preventDefault();
          void run();
        }}
      >
        <label>
          Baseline exposed acres
          <input value={baselineExposed} onChange={(e) => setBaselineExposed(e.target.value)} inputMode="decimal" />
        </label>
        <label>
          Alternative exposed acres
          <input value={altExposed} onChange={(e) => setAltExposed(e.target.value)} inputMode="decimal" />
        </label>
        <label>
          Alternative service cost (CAD)
          <input value={service} onChange={(e) => setService(e.target.value)} inputMode="decimal" />
        </label>
        <label>
          Assumed loss per acre (CAD)
          <input value={unitLoss} onChange={(e) => setUnitLoss(e.target.value)} inputMode="decimal" />
        </label>
        <label>
          Event probability
          <input value={probability} onChange={(e) => setProbability(e.target.value)} inputMode="decimal" />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? "Comparing…" : "Compare"}
        </button>
      </form>
      {error && <ErrorState message={error} />}
      {result && (
        <div className="stack-md">
          <table className="data-table">
            <caption>CAD totals per alternative (modeled)</caption>
            <thead>
              <tr>
                <th scope="col">Alternative</th>
                <th scope="col">Exposed ac</th>
                <th scope="col">Service CAD</th>
                <th scope="col">Expected loss CAD</th>
                <th scope="col">Total CAD</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Baseline</th>
                <td>{result.baseline.exposed_ac}</td>
                <td>{result.baseline.incremental_service_cad}</td>
                <td>{result.baseline.expected_loss_cad}</td>
                <td>{result.baseline.total_cad}</td>
              </tr>
              <tr>
                <th scope="row">Alternative</th>
                <td>{result.alternative.exposed_ac}</td>
                <td>{result.alternative.incremental_service_cad}</td>
                <td>{result.alternative.expected_loss_cad}</td>
                <td>{result.alternative.total_cad}</td>
              </tr>
            </tbody>
          </table>
          <p>
            <strong>Modeled advantage: {result.modeled_advantage_cad} CAD.</strong>{" "}
            {result.modeled_advantage_note}
          </p>
          <p>
            Break-even probability:{" "}
            {result.break_even.break_even_probability ??
              `— ${result.break_even.status} (${result.break_even.note})`}
          </p>
          <table className="data-table">
            <caption>Sensitivity across event probabilities</caption>
            <thead>
              <tr>
                <th scope="col">p</th>
                <th scope="col">Baseline CAD</th>
                <th scope="col">Alternative CAD</th>
                <th scope="col">Modeled advantage CAD</th>
              </tr>
            </thead>
            <tbody>
              {result.sensitivity.map((row) => (
                <tr key={row.event_probability}>
                  <td>{row.event_probability}</td>
                  <td>{row.baseline_cad}</td>
                  <td>{row.alternative_cad}</td>
                  <td>{row.modeled_advantage_cad}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            {String(result.assumptions.other_costs)} · omitted:{" "}
            {(Array.isArray(result.assumptions.omitted_categories)
              ? result.assumptions.omitted_categories
              : []
            ).join(", ")}
          </p>
        </div>
      )}
    </div>
  );
}

function Scenarios({ canManage }: { canManage: boolean }) {
  const plans = useApi<{ items: PlanRow[] }>("/api/v1/plans");
  const [items, setItems] = useState<ScenarioRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("Outage what-if");
  const [planId, setPlanId] = useState("");
  const [slots, setSlots] = useState("1 2");

  const reload = useCallback(async () => {
    try {
      const res = await apiGet<{ items: ScenarioRow[] }>("/api/v1/economics/scenarios");
      setItems(res.items);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Loading scenarios failed.");
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  if (items === null && error === null && plans.loading) return <LoadingState label="Loading scenarios…" />;
  if (plans.error) return <ErrorState message={plans.error} onRetry={plans.reload} />;

  return (
    <div className="stack-md">
      <p className="muted">
        What-if branches fork a plan's immutable snapshot with typed changes.
        Results are labeled MODELED; the base plan and live data never change.
      </p>
      {canManage && (plans.data?.items ?? []).length > 0 && (
        <form
          className="grid-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setError(null);
            const base = planId || plans.data!.items[0].id;
            try {
              await apiSend("/api/v1/economics/scenarios", "POST", {
                name,
                base_plan_id: base,
                changes: {
                  machine_outages: [
                    { machine_id: "C1", slots: slots.split(/\s+/).map(Number) },
                  ],
                },
              });
              await reload();
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Creating the scenario failed.");
            }
          }}
        >
          <label>
            Scenario name
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Base plan
            <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
              {(plans.data?.items ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.plan_type} · {p.status} · {p.totals.fulfilled_ac} ac (v{p.version})
                </option>
              ))}
            </select>
          </label>
          <label>
            C1 outage slots (space-separated)
            <input value={slots} onChange={(e) => setSlots(e.target.value)} />
          </label>
          <button type="submit">Branch + run (modeled)</button>
        </form>
      )}
      {error && <ErrorState message={error} />}
      <table className="data-table">
        <caption>Saved scenario branches</caption>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Status</th>
            <th scope="col">Created</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {(items ?? []).map((s) => (
            <tr key={s.id}>
              <td>{s.name}</td>
              <td>{s.status}</td>
              <td>{new Date(s.created_at).toLocaleString()}</td>
              <td>
                {canManage && s.status !== "DISCARDED" && (
                  <button
                    className="danger"
                    onClick={async () => {
                      try {
                        await apiSend(`/api/v1/economics/scenarios/${s.id}/discard`, "POST");
                        await reload();
                      } catch (err) {
                        setError(err instanceof ApiError ? err.message : "Discarding failed.");
                      }
                    }}
                  >
                    Discard
                  </button>
                )}
              </td>
            </tr>
          ))}
          {items && items.length === 0 && (
            <tr>
              <td colSpan={4}>No scenarios yet — branch one from a plan above.</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function Decisions({ canManage }: { canManage: boolean }) {
  const plans = useApi<{ items: PlanRow[] }>("/api/v1/plans");
  const [decisions, setDecisions] = useState<DecisionRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [planId, setPlanId] = useState("");
  const [rationale, setRationale] = useState("dry window confirmed");

  const load = useCallback(async () => {
    try {
      const res = await apiGet<{ items: DecisionRow[] }>("/api/v1/decisions");
      setDecisions(res.items);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Loading decisions failed.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (decisions === null && error === null && plans.loading) return <LoadingState label="Loading decisions…" />;
  if (plans.error) return <ErrorState message={plans.error} onRetry={plans.reload} />;

  const selected = (plans.data?.items ?? []).find(
    (p) => p.id === (planId || plans.data?.items?.[0]?.id),
  );

  return (
    <div className="stack-md">
      <p className="muted">
        Approval is authorized (manager), version-specific (the exact current
        candidate) and gated on independent verification and current data.
        Partial candidates need the explicit unmet acknowledgment; unknown
        constraints block execution-ready approval.
      </p>
      {canManage && selected && (
        <form
          className="grid-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setError(null);
            try {
              const plan = plans.data!.items.find((p) => p.id === selected.id)!;
              const body: Record<string, unknown> = {
                expected_version: plan.version,
                rationale,
              };
              if (plan.totals.unmet_ac > 0) {
                body.partial = true;
                body.acknowledged_unmet = [];
              }
              await apiSend(`/api/v1/plans/${selected.id}/approve`, "POST", body);
              await load();
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Approval failed.");
            }
          }}
        >
          <label>
            Plan
            <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
              {(plans.data?.items ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.plan_type} v{p.version} · {p.totals.fulfilled_ac}/{p.totals.unmet_ac} ac
                  {p.execution_ready ? " · execution-ready" : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            Rationale
            <input value={rationale} onChange={(e) => setRationale(e.target.value)} />
          </label>
          <button type="submit">Approve exact candidate</button>
        </form>
      )}
      {error && <ErrorState message={error} />}
      <table className="data-table">
        <caption>Decision records</caption>
        <thead>
          <tr>
            <th scope="col">Plan</th>
            <th scope="col">Version</th>
            <th scope="col">Status</th>
            <th scope="col">Partial</th>
            <th scope="col">Approved at</th>
          </tr>
        </thead>
        <tbody>
          {(decisions ?? []).map((d) => (
            <tr key={d.id}>
              <td>{d.plan_id}</td>
              <td>v{d.plan_version}</td>
              <td>{d.status}</td>
              <td>{d.partial ? "yes" : "no"}</td>
              <td>{new Date(d.approved_at).toLocaleString()}</td>
            </tr>
          ))}
          {decisions && decisions.length === 0 && (
            <tr>
              <td colSpan={5}>No approvals yet.</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function Ledger({ canManage }: { canManage: boolean }) {
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [taskRef, setTaskRef] = useState("F1");
  const [area, setArea] = useState("40");
  const [evidence, setEvidence] = useState("INVOICE");

  const load = useCallback(async () => {
    try {
      const res = await apiGet<Ledger>("/api/v1/outcomes");
      setLedger(res);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Loading the ledger failed.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (ledger === null && error === null) return <LoadingState label="Loading outcome ledger…" />;

  return (
    <div className="stack-md">
      <p className="muted">
        Actual observations are recorded independently with evidence and
        provenance, shown beside the modeled totals — never blended, and
        never treated as proof of causal savings.
      </p>
      {canManage && (
        <form
          className="grid-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setError(null);
            try {
              await apiSend("/api/v1/outcomes", "POST", {
                task_ref: taskRef,
                completed_area_ac: Number(area),
                evidence_type: evidence,
              });
              await load();
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Recording the outcome failed.");
            }
          }}
        >
          <label>
            Task
            <input value={taskRef} onChange={(e) => setTaskRef(e.target.value)} />
          </label>
          <label>
            Completed acres
            <input value={area} onChange={(e) => setArea(e.target.value)} inputMode="decimal" />
          </label>
          <label>
            Evidence
            <select value={evidence} onChange={(e) => setEvidence(e.target.value)}>
              <option>USER_ENTRY</option>
              <option>INVOICE</option>
              <option>SENSOR</option>
            </select>
          </label>
          <button type="submit">Record actual observation</button>
        </form>
      )}
      {error && <ErrorState message={error} />}
      {ledger && (
        <>
          <table className="data-table">
            <caption>Observed completions by task</caption>
            <thead>
              <tr>
                <th scope="col">Task</th>
                <th scope="col">Observed acres</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(ledger.observed_by_task_ac).map(([ref, ac]) => (
                <tr key={ref}>
                  <td>{ref}</td>
                  <td>{ac}</td>
                </tr>
              ))}
              {Object.keys(ledger.observed_by_task_ac).length === 0 && (
                <tr>
                  <td colSpan={2}>No observations recorded yet.</td>
                </tr>
              )}
            </tbody>
          </table>
          {ledger.modeled && (
            <p className="muted">
              Modeled plan total: {ledger.modeled.fulfilled_ac} ac. {ledger.modeled.note}.
            </p>
          )}
        </>
      )}
    </div>
  );
}
