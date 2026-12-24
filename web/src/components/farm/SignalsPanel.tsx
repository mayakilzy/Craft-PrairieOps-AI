import { useCallback, useState } from "react";

import { ApiError, apiSend } from "../../api/client";
import { useApi } from "../../hooks/useApi";
import { ErrorState } from "../ErrorState";
import { LoadingState } from "../LoadingState";

/** P03 Weather/Crop panel: signals with freshness and provenance, crop
 * readiness, reason-bearing work windows (forecast candidates, confirmed
 * windows, hypothetical scenarios) and the transparent baseline
 * evaluation. Reuses the portal's card/table styles. */

interface SignalItem {
  variable: string;
  value?: number;
  unit?: string;
  source?: string;
  issued_at?: string;
  valid_from?: string;
  valid_to?: string;
  expires_at?: string;
  origin?: string;
  state: string;
  note?: string;
}

interface SignalsCurrent {
  mode: string;
  now: string;
  retrieval_state: string;
  last_success_at: string | null;
  items: SignalItem[];
}

interface SourceStatus {
  mode: string;
  state: string;
  last_success_at: string | null;
  last_error: string | null;
}

interface RuleItem {
  rule_id: string;
  version: number;
  operation: string;
  conditions: Record<string, unknown>;
  validation_status: string;
  limitations: string;
  active: boolean;
}

interface WindowItem {
  id: string;
  field_ref: string;
  result: string;
  reasons: string[];
  provenance: string;
  signal_state: string;
  readiness_status: string;
  execution_ready: boolean;
  expired: boolean;
  stale: boolean;
  stale_reason: string | null;
  state_version: number;
  slot_start_at: string;
  slot_end_at: string;
  assumed_inputs: Record<string, unknown>;
  confirmed_by: string | null;
  confirmed_at: string | null;
  confirmed_from_assessment_id: string | null;
  created_at: string;
}

interface EvaluationRun {
  version: number;
  status: string;
  method: string;
  train_rate: number | null;
  brier: number | null;
  train_count: number;
  test_count: number;
  coverage_pct: number | null;
  limitations: string;
  lineage: Record<string, unknown>;
}

interface EvaluationResult extends EvaluationRun {
  predictions?: { event_time: string; probability: number; label: number }[];
  insufficient_reason?: string;
}

const READINESS_OPTIONS = ["READY", "NOT_READY", "UNKNOWN"];

function stateBadgeClass(state: string): string {
  if (state === "FRESH") return "badge badge-ok";
  if (state === "STALE") return "badge badge-warn";
  return "badge badge-missing";
}

function resultBadgeClass(result: string): string {
  if (result === "ELIGIBLE") return "badge badge-ok";
  if (result === "INELIGIBLE") return "badge badge-error";
  return "badge badge-warn";
}

function fmt(ts: string | null | undefined): string {
  if (!ts) return "—";
  return ts.replace("T", " ").replace("Z", " UTC").slice(0, 19);
}

export function SignalsPanel({
  fields,
  canManage,
  onChanged,
}: {
  fields: { ref: string; name: string }[];
  canManage: boolean;
  onChanged: () => void;
}) {
  const current = useApi<SignalsCurrent>("/api/v1/signals/current");
  const status = useApi<SourceStatus>("/api/v1/signals/status");
  const rules = useApi<{ items: RuleItem[] }>("/api/v1/signals/rules");
  const windows = useApi<{ items: WindowItem[] }>("/api/v1/signals/windows");
  const runs = useApi<{ items: EvaluationRun[] }>("/api/v1/signals/evaluation/runs");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // readiness form
  const [readinessField, setReadinessField] = useState(fields[0]?.ref ?? "");
  const [readinessStatus, setReadinessStatus] = useState("READY");
  const [moisture, setMoisture] = useState("");

  // evaluation form
  const [evaluation, setEvaluation] = useState<EvaluationResult | null>(null);

  // hypothetical form
  const [hypoField, setHypoField] = useState(fields[0]?.ref ?? "");
  const [hypoPrecip, setHypoPrecip] = useState("0.10");
  const [hypoReadiness, setHypoReadiness] = useState("READY");
  const [hypoResult, setHypoResult] = useState<WindowItem | null>(null);

  const reloadAll = useCallback(() => {
    current.reload();
    status.reload();
    windows.reload();
    runs.reload();
    onChanged();
  }, [current, status, windows, runs, onChanged]);

  async function run(action: () => Promise<unknown>, okNotice: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(okNotice);
      reloadAll();
    } catch (e) {
      setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  const alerts: string[] = [];
  const c = current.data;
  if (c) {
    if (c.retrieval_state && c.retrieval_state !== "OK") {
      alerts.push(`Weather source state: ${c.retrieval_state} (last success ${fmt(c.last_success_at)}).`);
    }
    for (const item of c.items) {
      if (item.state === "STALE") {
        alerts.push(`${item.variable}: signal is stale (expired ${fmt(item.expires_at)}) — source and time retained.`);
      } else if (item.state === "MISSING") {
        alerts.push(`${item.variable}: no signal available${item.note ? ` — ${item.note}` : ""}.`);
      }
    }
  }
  for (const w of windows.data?.items ?? []) {
    if (w.stale) {
      alerts.push(`Window on ${w.field_ref} (${w.result}) is stale: ${w.stale_reason}.`);
      break;
    }
  }
  for (const w of windows.data?.items ?? []) {
    if (w.expired && w.provenance === "USER_CONFIRMED") {
      alerts.push(`Confirmed window on ${w.field_ref} has expired and is no longer execution-ready.`);
      break;
    }
  }

  return (
    <section className="stack" aria-label="Weather and crop signals">
      <div className="card">
        <h2>Weather signals — source, freshness and provenance</h2>
        <p className="muted">
          Mode <strong>{c?.mode ?? "…"}</strong> · retrieval state{" "}
          <strong>{c?.retrieval_state ?? "…"}</strong> · read at {fmt(c?.now)}.
          A failed or unavailable source keeps the last valid data with an
          honest stale warning — never a dummy value, never synthetic data
          under a public label.
        </p>
        {canManage && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              run(() => apiSend("/api/v1/signals/refresh", "POST", {}), "Source refreshed.")
            }
          >
            Refresh source (authorized)
          </button>
        )}
        {status.data?.last_error && (
          <p className="muted" role="note">
            Last source error: {status.data.last_error}
          </p>
        )}
        {current.loading ? (
          <LoadingState />
        ) : current.error ? (
          <ErrorState message={current.error} />
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Variable</th>
                  <th>Value</th>
                  <th>Source</th>
                  <th>Issued / valid / expires (UTC)</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                {(c?.items ?? []).map((item) => (
                  <tr key={item.variable}>
                    <td>{item.variable}</td>
                    <td>
                      {item.value !== undefined
                        ? `${item.value} ${item.unit ?? ""}`
                        : "—"}
                    </td>
                    <td>
                      {item.source ?? "—"}
                      {item.origin ? ` (${item.origin})` : ""}
                    </td>
                    <td>
                      {fmt(item.issued_at)} / {fmt(item.valid_from)}–{fmt(item.valid_to)} / exp{" "}
                      {fmt(item.expires_at)}
                    </td>
                    <td>
                      <span className={stateBadgeClass(item.state)}>{item.state}</span>
                      {item.note ? <div className="muted">{item.note}</div> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {alerts.length > 0 && (
        <div className="card" aria-label="Actionable alerts">
          <h2>Alerts</h2>
          <ul>
            {alerts.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="card">
        <h2>Crop readiness — confirmed observation</h2>
        <p className="muted">
          Readiness is human-confirmed, never assumed. Changing it records a
          change event and marks previous window assessments for that field
          stale (prior results stay traceable below).
        </p>
        {canManage ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void run(
                () =>
                  apiSend("/api/v1/signals/readiness", "POST", {
                    field_ref: readinessField,
                    status: readinessStatus,
                    ...(moisture ? { moisture_pct: Number(moisture) } : {}),
                  }),
                `Readiness for ${readinessField} recorded as ${readinessStatus}.`,
              );
            }}
          >
            <label>
              Field{" "}
              <select
                value={readinessField}
                onChange={(e) => setReadinessField(e.target.value)}
                required
              >
                {fields.map((f) => (
                  <option key={f.ref} value={f.ref}>
                    {f.ref} — {f.name}
                  </option>
                ))}
              </select>
            </label>{" "}
            <label>
              Status{" "}
              <select value={readinessStatus} onChange={(e) => setReadinessStatus(e.target.value)}>
                {READINESS_OPTIONS.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>{" "}
            <label>
              Moisture %{" "}
              <input
                type="number"
                min="0"
                max="100"
                step="0.1"
                value={moisture}
                onChange={(e) => setMoisture(e.target.value)}
                style={{ width: "6rem" }}
                placeholder="optional"
              />
            </label>{" "}
            <button type="submit" disabled={busy}>
              Record readiness
            </button>
          </form>
        ) : (
          <p className="muted">Read your organization&apos;s latest observations below.</p>
        )}
      </div>

      <div className="card">
        <h2>Work windows — forecast candidates, confirmed windows, hypotheticals</h2>
        <p className="muted">
          Every slot carries ELIGIBLE / INELIGIBLE / UNKNOWN with explicit
          reasons and the rule version that produced it. Forecast candidates
          are uncertain estimates. Confirming a window targets one stored
          eligible candidate, revalidates it against current inputs and
          records who confirmed it — a stale or expired window is never
          execution-ready, and actual plan approval stays with the planning
          workflow. Hypothetical scenarios are never execution-ready.
          {rules.data?.items?.[0]
            ? ` Active rule: ${rules.data.items[0].rule_id} v${rules.data.items[0].version} (${rules.data.items[0].validation_status} — ${rules.data.items[0].limitations}).`
            : ""}
        </p>
        {canManage && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void run(
                () =>
                  apiSend("/api/v1/signals/windows/evaluate", "POST", {
                    field_ref: readinessField,
                    slot_minutes: 30,
                  }),
                "Window evaluated — see the list below.",
              );
            }}
          >
            <label>
              Evaluate field{" "}
              <select
                value={readinessField}
                onChange={(e) => setReadinessField(e.target.value)}
              >
                {fields.map((f) => (
                  <option key={f.ref} value={f.ref}>
                    {f.ref}
                  </option>
                ))}
              </select>
            </label>{" "}
            <button type="submit" disabled={busy}>
              Evaluate forecast candidate
            </button>
          </form>
        )}
        {windows.loading ? (
          <LoadingState />
        ) : windows.error ? (
          <ErrorState message={windows.error} />
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Slot (UTC)</th>
                  <th>Result</th>
                  <th>Reasons</th>
                  <th>Provenance</th>
                  <th>Version</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {(windows.data?.items ?? []).slice(0, 12).map((w) => (
                  <tr key={w.id} className={w.stale ? "row-stale" : undefined}>
                    <td>{w.field_ref}</td>
                    <td>
                      {fmt(w.slot_start_at)} → {fmt(w.slot_end_at)}
                    </td>
                    <td>
                      <span className={resultBadgeClass(w.result)}>{w.result}</span>
                      {w.stale && (
                        <div className="muted">stale: {w.stale_reason} (v{w.state_version})</div>
                      )}
                      {w.expired && <div className="muted">expired (in the past)</div>}
                    </td>
                    <td>{w.reasons.join(", ")}</td>
                    <td>
                      {w.provenance}
                      {w.provenance === "HYPOTHETICAL" && (
                        <div className="muted">assumed: {JSON.stringify(w.assumed_inputs)}</div>
                      )}
                      {w.confirmed_by && (
                        <div className="muted">
                          confirmed by {w.confirmed_by} at {fmt(w.confirmed_at)}
                        </div>
                      )}
                    </td>
                    <td>
                      v{w.state_version}
                      {w.execution_ready ? " · execution-ready" : " · not execution-ready"}
                    </td>
                    <td>
                      {canManage &&
                        w.provenance === "FORECAST_CANDIDATE" &&
                        w.result === "ELIGIBLE" &&
                        !w.stale &&
                        !w.expired && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void run(
                                () =>
                                  apiSend("/api/v1/signals/windows/confirm", "POST", {
                                    assessment_id: w.id,
                                    expected_state_version: w.state_version,
                                  }),
                                "Window confirmed — boundary and current inputs revalidated.",
                              )
                            }
                          >
                            Confirm window
                          </button>
                        )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {canManage && (
        <div className="card">
          <h2>Hypothetical scenario — explicit manual assumptions</h2>
          <p className="muted">
            When signals are missing or stale you may still reason with
            manual hypothetical inputs. The scenario stays provenance
            MANUAL_ASSUMPTION and is never execution-ready.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setBusy(true);
              setError(null);
              setHypoResult(null);
              apiSend<WindowItem>("/api/v1/signals/windows/hypothetical", "POST", {
                field_ref: hypoField,
                assumed_precip_probability: Number(hypoPrecip),
                assumed_readiness: hypoReadiness,
              })
                .then((res) => {
                  setHypoResult(res);
                  windows.reload();
                })
                .catch((e: unknown) =>
                  setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed."),
                )
                .finally(() => setBusy(false));
            }}
          >
            <label>
              Field{" "}
              <select value={hypoField} onChange={(e) => setHypoField(e.target.value)}>
                {fields.map((f) => (
                  <option key={f.ref} value={f.ref}>
                    {f.ref}
                  </option>
                ))}
              </select>
            </label>{" "}
            <label>
              Assumed precip probability{" "}
              <input
                type="number"
                min="0"
                max="1"
                step="0.05"
                value={hypoPrecip}
                onChange={(e) => setHypoPrecip(e.target.value)}
                style={{ width: "6rem" }}
              />
            </label>{" "}
            <label>
              Assumed readiness{" "}
              <select value={hypoReadiness} onChange={(e) => setHypoReadiness(e.target.value)}>
                {READINESS_OPTIONS.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>{" "}
            <button type="submit" disabled={busy}>
              Run hypothetical
            </button>
          </form>
          {hypoResult && (
            <p role="status">
              <span className={resultBadgeClass(hypoResult.result)}>
                {hypoResult.result}
              </span>{" "}
              reasons: {hypoResult.reasons.join(", ")} —{" "}
              <strong>not execution-ready</strong> (manual assumption).
            </p>
          )}
        </div>
      )}

      <div className="card">
        <h2>Transparent predictive evaluation — baseline</h2>
        <p className="muted">
          A real evaluation pipeline: validated labels and issued timestamps,
          chronological training/holdout separation with no future leakage,
          a constant empirical-rate baseline scored with the Brier score.
          The synthetic fixture demonstrates the mechanics — not proven
          agronomic accuracy in Saskatchewan.
        </p>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError(null);
            setEvaluation(null);
            apiSend<EvaluationResult>("/api/v1/signals/evaluation/run", "POST", {
              source: "fixture",
            })
              .then((res) => {
                setEvaluation(res);
                runs.reload();
              })
              .catch((e: unknown) =>
                setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed."),
              )
              .finally(() => setBusy(false));
          }}
        >
          Run baseline on the synthetic fixture (signals_case.json)
        </button>
        {evaluation && (
          <div role="status">
            {evaluation.status === "COMPLETED" ? (
              <p>
                Status <strong>{evaluation.status}</strong> · method{" "}
                {evaluation.method} · train rate <strong>{evaluation.train_rate}</strong> ·
                holdout Brier <strong>{evaluation.brier}</strong> · samples{" "}
                {evaluation.train_count} train / {evaluation.test_count} holdout · coverage{" "}
                {evaluation.coverage_pct}% · persisted as version{" "}
                <strong>v{evaluation.version}</strong> with data lineage.
              </p>
            ) : (
              <p>
                Status <strong>{evaluation.status}</strong>: {evaluation.insufficient_reason} —
                no score is fabricated.
              </p>
            )}
            <p className="muted">{evaluation.limitations}</p>
          </div>
        )}
        {runs.data && runs.data.items.length > 0 && (
          <details>
            <summary>Persisted evaluation runs ({runs.data.items.length})</summary>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Train rate</th>
                    <th>Brier</th>
                    <th>Samples</th>
                    <th>Coverage</th>
                    <th>Lineage</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.data.items.map((r) => (
                    <tr key={r.version}>
                      <td>v{r.version}</td>
                      <td>{r.status}</td>
                      <td>{r.train_rate ?? "—"}</td>
                      <td>{r.brier ?? "—"}</td>
                      <td>
                        {r.train_count}/{r.test_count}
                      </td>
                      <td>{r.coverage_pct ?? "—"}%</td>
                      <td className="muted">{String(r.lineage.source ?? "—")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}
      </div>

      {error && <ErrorState message={error} />}
      {notice && (
        <p role="status" className="muted">
          {notice}
        </p>
      )}
    </section>
  );
}
