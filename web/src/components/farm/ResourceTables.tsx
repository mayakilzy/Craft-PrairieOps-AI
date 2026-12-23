import { useState } from "react";
import { ApiError, apiSend } from "../../api/client";
import type {
  AvailabilityItem,
  MachineItem,
  OperatorItem,
  StorageItem,
  TaskItem,
} from "../../api/types";

/**
 * Farm resource center (P02, FARM-03; review-01 Task 6 adds practical
 * modification controls): machinery, operators, availability intervals,
 * storage/transport and work tasks. Create forms above honest tables;
 * edits are version-guarded; completion cannot exceed the remaining
 * acreage; unavailable resources are labeled, never silently assumed.
 */

type SendFn = (
  path: string,
  payload: unknown,
  method?: "POST" | "PATCH" | "DELETE",
) => Promise<void>;

function useFormFields<T extends Record<string, string>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const set =
    (key: keyof T) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      setValues((v) => ({ ...v, [key]: e.target.value }));
  return [values, set, setValues, () => setValues(initial)] as const;
}

function fmtLocal(iso: string | null, timezone: string): string {
  if (!iso) return "—";
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      dateStyle: "short",
      timeStyle: "short",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

function Err({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p className="form-error" role="alert">
      {message}
    </p>
  );
}

export function ResourceCenter({
  machines,
  operators,
  availability,
  storage,
  tasks,
  fields,
  timezone,
  canManage,
  onChanged,
}: {
  machines: MachineItem[];
  operators: OperatorItem[];
  availability: AvailabilityItem[];
  storage: StorageItem[];
  tasks: TaskItem[];
  fields: { ref: string; name: string; state: string }[];
  timezone: string;
  canManage: boolean;
  onChanged: () => void;
}) {
  const [error, setError] = useState<string | null>(null);

  async function send(
    path: string,
    payload: unknown,
    method: "POST" | "PATCH" | "DELETE" = "POST",
  ) {
    try {
      setError(null);
      await apiSend(path, method, payload);
      onChanged();
    } catch (e) {
      setError(
        e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.",
      );
    }
  }

  return (
    <section className="card" aria-labelledby="resources-heading">
      <h2 id="resources-heading">Resource center</h2>
      <p className="muted">
        Machinery with capability and rate (ac/h), operators with explicit hour
        limits, availability intervals (UTC, stored exactly; shown in{" "}
        {timezone}), storage/transport constraints (tonnes) and work tasks.
        Unavailable or incomplete resources are labeled, never silently
        assumed.
      </p>
      <Err message={error} />

      <MachinesSection machines={machines} canManage={canManage} send={send} />
      <OperatorsSection operators={operators} canManage={canManage} send={send} />
      <AvailabilitySection
        machines={machines}
        operators={operators}
        availability={availability}
        timezone={timezone}
        canManage={canManage}
        send={send}
      />
      <StorageSection storage={storage} canManage={canManage} send={send} />
      <TasksSection
        tasks={tasks}
        fields={fields}
        timezone={timezone}
        canManage={canManage}
        send={send}
      />
    </section>
  );
}

function MachinesSection({
  machines,
  canManage,
  send,
}: {
  machines: MachineItem[];
  canManage: boolean;
  send: SendFn;
}) {
  const [values, set, , reset] = useFormFields({
    ref: "",
    name: "",
    equipment_type: "COMBINE",
    capabilities: "HARVEST",
    rate: "40",
  });
  const disabled = !(canManage && values.ref && values.name && values.rate);

  return (
    <div className="resource-block">
      <h3>Machinery</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Ref</th>
              <th scope="col">Name</th>
              <th scope="col">Type</th>
              <th scope="col">Capabilities</th>
              <th scope="col">Rate (ac/h)</th>
              <th scope="col">Status</th>
              {canManage && <th scope="col">Edit</th>}
            </tr>
          </thead>
          <tbody>
            {machines.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 7 : 6} className="muted">
                  No machines recorded yet.
                </td>
              </tr>
            ) : (
              machines.map((m) => (
                <tr key={m.id}>
                  <td>{m.ref}</td>
                  <td>{m.name}</td>
                  <td>{m.equipment_type}</td>
                  <td>{m.capabilities.join(", ")}</td>
                  <td className="num">{m.rate_ac_per_h}</td>
                  <td>
                    {m.status === "ACTIVE" ? (
                      "ACTIVE"
                    ) : (
                      <span className="badge warn">INACTIVE (unavailable)</span>
                    )}
                  </td>
                  {canManage && (
                    <td>
                      <span className="inline-form">
                        <input
                          type="number"
                          min="0.01"
                          step="0.01"
                          defaultValue={String(m.rate_ac_per_h)}
                          aria-label={`New rate for ${m.ref}`}
                        />{" "}
                        <button
                          className="button small"
                          type="button"
                          onClick={(e) =>
                            void send(
                              `/api/v1/farm/machines/${m.ref}`,
                              {
                                rate_ac_per_h: Number(
                                  (e.currentTarget.previousSibling as HTMLInputElement).value,
                                ),
                                expected_version: m.state_version,
                              },
                              "PATCH",
                            )
                          }
                        >
                          Save rate
                        </button>{" "}
                        <button
                          className="button small secondary"
                          type="button"
                          onClick={() =>
                            void send(
                              `/api/v1/farm/machines/${m.ref}`,
                              {
                                status: m.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
                                expected_version: m.state_version,
                              },
                              "PATCH",
                            )
                          }
                        >
                          {m.status === "ACTIVE" ? "Deactivate" : "Activate"}
                        </button>
                      </span>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {canManage && (
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            void send("/api/v1/farm/machines", {
              ref: values.ref,
              name: values.name,
              equipment_type: values.equipment_type,
              capabilities: values.capabilities
                .split(";")
                .map((c) => c.trim())
                .filter(Boolean),
              rate_ac_per_h: Number(values.rate),
            }).then(reset);
          }}
        >
          <label>
            Ref
            <input value={values.ref} onChange={set("ref")} required />
          </label>
          <label>
            Name
            <input value={values.name} onChange={set("name")} required />
          </label>
          <label>
            Equipment type
            <input value={values.equipment_type} onChange={set("equipment_type")} />
          </label>
          <label>
            Capabilities (";" separated)
            <input value={values.capabilities} onChange={set("capabilities")} />
          </label>
          <label>
            Rate (ac/h)
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={values.rate}
              onChange={set("rate")}
              required
            />
          </label>
          <button className="button" disabled={disabled} type="submit">
            Add machine
          </button>
        </form>
      )}
    </div>
  );
}

function OperatorsSection({
  operators,
  canManage,
  send,
}: {
  operators: OperatorItem[];
  canManage: boolean;
  send: SendFn;
}) {
  const [values, set, , reset] = useFormFields({
    ref: "",
    name: "",
    capabilities: "HARVEST",
    hours: "10",
  });
  const disabled = !(canManage && values.ref && values.name && values.hours);

  return (
    <div className="resource-block">
      <h3>Operators</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Ref</th>
              <th scope="col">Name</th>
              <th scope="col">Capabilities</th>
              <th scope="col">Max hours</th>
              <th scope="col">Status</th>
              {canManage && <th scope="col">Edit</th>}
            </tr>
          </thead>
          <tbody>
            {operators.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 6 : 5} className="muted">
                  No operators recorded yet.
                </td>
              </tr>
            ) : (
              operators.map((o) => (
                <tr key={o.id}>
                  <td>{o.ref}</td>
                  <td>{o.name}</td>
                  <td>{o.capabilities.join(", ")}</td>
                  <td className="num">{o.max_scheduled_hours}</td>
                  <td>
                    {o.status === "ACTIVE" ? (
                      "ACTIVE"
                    ) : (
                      <span className="badge warn">INACTIVE</span>
                    )}
                  </td>
                  {canManage && (
                    <td>
                      <button
                        className="button small secondary"
                        type="button"
                        onClick={() =>
                          void send(
                            `/api/v1/farm/operators/${o.ref}`,
                            {
                              status: o.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
                              expected_version: o.state_version,
                            },
                            "PATCH",
                          )
                        }
                      >
                        {o.status === "ACTIVE" ? "Deactivate" : "Activate"}
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {canManage && (
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            void send("/api/v1/farm/operators", {
              ref: values.ref,
              name: values.name,
              capabilities: values.capabilities
                .split(";")
                .map((c) => c.trim())
                .filter(Boolean),
              max_scheduled_hours: Number(values.hours),
            }).then(reset);
          }}
        >
          <label>
            Ref
            <input value={values.ref} onChange={set("ref")} required />
          </label>
          <label>
            Name
            <input value={values.name} onChange={set("name")} required />
          </label>
          <label>
            Capabilities (";" separated)
            <input value={values.capabilities} onChange={set("capabilities")} />
          </label>
          <label>
            Max scheduled hours
            <input
              type="number"
              min="0.5"
              max="24"
              step="0.5"
              value={values.hours}
              onChange={set("hours")}
              required
            />
          </label>
          <button className="button" disabled={disabled} type="submit">
            Add operator
          </button>
        </form>
      )}
    </div>
  );
}

function AvailabilitySection({
  machines,
  operators,
  availability,
  timezone,
  canManage,
  send,
}: {
  machines: MachineItem[];
  operators: OperatorItem[];
  availability: AvailabilityItem[];
  timezone: string;
  canManage: boolean;
  send: SendFn;
}) {
  const [values, set, setValues] = useFormFields({
    resource_type: "MACHINE",
    resource_ref: machines[0]?.ref ?? "",
    start: "2027-09-16T14:00:00+00:00",
    end: "2027-09-16T18:00:00+00:00",
    status: "AVAILABLE",
  });

  return (
    <div className="resource-block">
      <h3>Availability intervals</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Resource</th>
              <th scope="col">Start (local)</th>
              <th scope="col">End (local)</th>
              <th scope="col">Status</th>
              <th scope="col">Cause</th>
              {canManage && <th scope="col">Remove</th>}
            </tr>
          </thead>
          <tbody>
            {availability.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 6 : 5} className="muted">
                  No availability intervals recorded yet.
                </td>
              </tr>
            ) : (
              availability.map((a) => (
                <tr key={a.id}>
                  <td>
                    {a.resource_type} {a.resource_ref}
                  </td>
                  <td>{fmtLocal(a.start_at, timezone)}</td>
                  <td>{fmtLocal(a.end_at, timezone)}</td>
                  <td>{a.status}</td>
                  <td>{a.cause ?? "—"}</td>
                  {canManage && (
                    <td>
                      <button
                        className="button small secondary"
                        type="button"
                        onClick={() => void send(`/api/v1/farm/availability/${a.id}`, null, "DELETE")}
                      >
                        Remove
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {canManage && (
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            void send("/api/v1/farm/availability", {
              resource_type: values.resource_type,
              resource_ref: values.resource_ref,
              start_at: values.start,
              end_at: values.end,
              status: values.status,
            });
          }}
        >
          <label>
            Resource type
            <select
              value={values.resource_type}
              onChange={(e) =>
                setValues({
                  ...values,
                  resource_type: e.target.value,
                  resource_ref:
                    e.target.value === "MACHINE"
                      ? (machines[0]?.ref ?? "")
                      : (operators[0]?.ref ?? ""),
                })
              }
            >
              <option value="MACHINE">Machine</option>
              <option value="OPERATOR">Operator</option>
            </select>
          </label>
          <label>
            Resource ref
            <select
              value={values.resource_ref}
              onChange={(e) => setValues({ ...values, resource_ref: e.target.value })}
            >
              {(values.resource_type === "MACHINE" ? machines : operators).map((r) => (
                <option key={r.ref} value={r.ref}>
                  {r.ref}
                </option>
              ))}
              {(values.resource_type === "MACHINE" ? machines : operators).length === 0 && (
                <option value="">— none available —</option>
              )}
            </select>
          </label>
          <label>
            Start (UTC)
            <input value={values.start} onChange={set("start")} required />
          </label>
          <label>
            End (UTC)
            <input value={values.end} onChange={set("end")} required />
          </label>
          <label>
            Status
            <select
              value={values.status}
              onChange={(e) => setValues({ ...values, status: e.target.value })}
            >
              <option value="AVAILABLE">Available</option>
              <option value="UNAVAILABLE">Unavailable</option>
            </select>
          </label>
          <button className="button" disabled={!values.resource_ref} type="submit">
            Add interval
          </button>
        </form>
      )}
    </div>
  );
}

function StorageSection({
  storage,
  canManage,
  send,
}: {
  storage: StorageItem[];
  canManage: boolean;
  send: SendFn;
}) {
  const [values, set, setValues, reset] = useFormFields({
    ref: "",
    kind: "STORAGE",
    name: "",
    capacity: "250",
  });
  const disabled = !(canManage && values.ref && values.name);

  return (
    <div className="resource-block">
      <h3>Storage &amp; transport</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Ref</th>
              <th scope="col">Kind</th>
              <th scope="col">Name</th>
              <th scope="col">Capacity (t)</th>
              <th scope="col">Status</th>
              {canManage && <th scope="col">Edit</th>}
            </tr>
          </thead>
          <tbody>
            {storage.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 6 : 5} className="muted">
                  No storage or transport constraints recorded — the demo
                  fixture leaves this intentionally unconstrained.
                </td>
              </tr>
            ) : (
              storage.map((s) => (
                <tr key={s.id}>
                  <td>{s.ref}</td>
                  <td>{s.kind}</td>
                  <td>{s.name}</td>
                  <td className="num">{s.capacity_tonnes}</td>
                  <td>{s.status}</td>
                  {canManage && (
                    <td>
                      <button
                        className="button small secondary"
                        type="button"
                        onClick={() =>
                          void send(
                            `/api/v1/farm/storage/${s.ref}`,
                            {
                              status: s.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
                              expected_version: s.state_version,
                            },
                            "PATCH",
                          )
                        }
                      >
                        {s.status === "ACTIVE" ? "Deactivate" : "Activate"}
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {canManage && (
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            void send("/api/v1/farm/storage", {
              ref: values.ref,
              kind: values.kind,
              name: values.name,
              capacity_tonnes: Number(values.capacity),
            }).then(reset);
          }}
        >
          <label>
            Ref
            <input value={values.ref} onChange={set("ref")} required />
          </label>
          <label>
            Kind
            <select
              value={values.kind}
              onChange={(e) => setValues({ ...values, kind: e.target.value })}
            >
              <option value="STORAGE">Storage</option>
              <option value="TRANSPORT">Transport</option>
            </select>
          </label>
          <label>
            Name
            <input value={values.name} onChange={set("name")} required />
          </label>
          <label>
            Capacity (tonnes)
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={values.capacity}
              onChange={set("capacity")}
              required
            />
          </label>
          <button className="button" disabled={disabled} type="submit">
            Add storage/transport
          </button>
        </form>
      )}
    </div>
  );
}

function TasksSection({
  tasks,
  fields,
  timezone,
  canManage,
  send,
}: {
  tasks: TaskItem[];
  fields: { ref: string; name: string; state: string }[];
  timezone: string;
  canManage: boolean;
  send: SendFn;
}) {
  const [completed, setCompleted] = useState<Record<string, string>>({});
  const [values, set, setValues, reset] = useFormFields({
    ref: "",
    field_ref: fields[0]?.ref ?? "",
    required: "80",
    window_start: "2027-09-16T14:00:00+00:00",
    window_end: "2027-09-16T18:00:00+00:00",
    priority: "1",
  });
  const activeFields = fields.filter((f) => f.state === "ACTIVE");
  const disabled = !(canManage && values.ref && values.field_ref && values.required);

  return (
    <div className="resource-block">
      <h3>Work tasks</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Ref</th>
              <th scope="col">Field</th>
              <th scope="col">Required (ac)</th>
              <th scope="col">Remaining (ac)</th>
              <th scope="col">Window (local)</th>
              <th scope="col">Status</th>
              {canManage && <th scope="col">Record completion</th>}
            </tr>
          </thead>
          <tbody>
            {tasks.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 7 : 6} className="muted">
                  No work tasks recorded yet.
                </td>
              </tr>
            ) : (
              tasks.map((t) => (
                <tr key={t.id}>
                  <td>{t.ref}</td>
                  <td>{t.field_ref}</td>
                  <td className="num">{t.required_area_ac}</td>
                  <td className="num">{t.remaining_area_ac}</td>
                  <td>
                    {fmtLocal(t.window_start_at, timezone)} –{" "}
                    {fmtLocal(t.window_end_at, timezone)}
                  </td>
                  <td>{t.status}</td>
                  {canManage && (
                    <td>
                      {t.status === "DONE" ? (
                        <span className="muted">complete</span>
                      ) : (
                        <span className="inline-form">
                          <input
                            type="number"
                            min="0.01"
                            step="0.01"
                            max={t.remaining_area_ac}
                            placeholder="ac"
                            aria-label={`Completed acres for ${t.ref}`}
                            value={completed[t.ref] ?? ""}
                            onChange={(e) =>
                              setCompleted({ ...completed, [t.ref]: e.target.value })
                            }
                          />{" "}
                          <button
                            className="button small"
                            type="button"
                            disabled={!completed[t.ref]}
                            onClick={() =>
                              void send(
                                `/api/v1/farm/tasks/${t.ref}`,
                                {
                                  completed_area_ac: Number(completed[t.ref]),
                                  expected_version: t.state_version,
                                },
                                "PATCH",
                              )
                            }
                          >
                            Record
                          </button>
                        </span>
                      )}
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {canManage && (
        <form
          className="form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            void send("/api/v1/farm/tasks", {
              ref: values.ref,
              field_ref: values.field_ref,
              required_area_ac: Number(values.required),
              window_start_at: values.window_start || undefined,
              window_end_at: values.window_end || undefined,
              priority: Number(values.priority),
            }).then(reset);
          }}
        >
          <h3 className="wide">Create a work task</h3>
          <label>
            Ref
            <input value={values.ref} onChange={set("ref")} required />
          </label>
          <label>
            Field
            <select
              value={values.field_ref}
              onChange={(e) => setValues({ ...values, field_ref: e.target.value })}
            >
              {activeFields.map((f) => (
                <option key={f.ref} value={f.ref}>
                  {f.ref} — {f.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Required area (ac)
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={values.required}
              onChange={set("required")}
              required
            />
          </label>
          <label>
            Window start (UTC)
            <input value={values.window_start} onChange={set("window_start")} />
          </label>
          <label>
            Window end (UTC)
            <input value={values.window_end} onChange={set("window_end")} />
          </label>
          <label>
            Priority (1–10)
            <input
              type="number"
              min="1"
              max="10"
              value={values.priority}
              onChange={set("priority")}
            />
          </label>
          <button className="button" disabled={disabled} type="submit">
            Create task
          </button>
        </form>
      )}
    </div>
  );
}
