import { useRef, useState } from "react";
import { ApiError, apiSend } from "../../api/client";
import type {
  ImportCommitResponse,
  ImportPreviewResponse,
} from "../../api/types";

/**
 * CSV / GeoJSON import wizard (P02, FARM-04): choose format → load file or
 * paste → preview (no writes) → review row errors, duplicates and warnings
 * → explicit commit (atomic or per-row). The preview step writes zero rows
 * server-side; the commit requires a confirmation click.
 */

const RECORD_TYPES = ["fields", "machines", "operators", "tasks"] as const;

const EXAMPLES: Record<string, string> = {
  "geojson:fields": JSON.stringify(
    {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          properties: {
            ref: "FX9",
            name: "Imported Demo Field",
            crop_code: "WHEAT",
            season_ref: "SEASON_2027",
            declared_area_ac: 95,
          },
          geometry: {
            type: "Polygon",
            coordinates: [
              [
                [-106.68, 52.01],
                [-106.67, 52.01],
                [-106.67, 52.015],
                [-106.68, 52.015],
                [-106.68, 52.01],
              ],
            ],
          },
        },
      ],
    },
    null,
    2,
  ),
  "csv:fields": "ref,name,crop_code,season_ref,declared_area_ac\nFX9,Imported Field,WHEAT,SEASON_2027,95",
  "csv:machines":
    "ref,name,equipment_type,capabilities,rate_ac_per_h\nMCSV1,Imported Combine,COMBINE,HARVEST,40",
  "csv:operators":
    "ref,name,capabilities,max_scheduled_hours\nOCSV1,Imported Operator,HARVEST,10",
  "csv:tasks":
    "ref,field_ref,required_area_ac,window_start_at,window_end_at\nTX9,F1,80,2027-09-16T14:00:00+00:00,2027-09-16T18:00:00+00:00",
};

export function ImportWizard({
  onCommitted,
}: {
  onCommitted: () => void;
}) {
  const [format, setFormat] = useState<"geojson" | "csv">("geojson");
  const [recordType, setRecordType] = useState<string>("fields");
  const [content, setContent] = useState("");
  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportCommitResponse | null>(null);
  const [acceptOverlaps, setAcceptOverlaps] = useState(false);
  const [disposableDemo, setDisposableDemo] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const key = format === "geojson" ? "geojson:fields" : `csv:${recordType}`;

  async function loadFile(file: File): Promise<void> {
    const text = await file.text();
    setContent(text);
    setPreview(null);
    setResult(null);
  }

  async function runPreview(): Promise<void> {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: Record<string, unknown> = { format, content };
      if (format === "csv") body.record_type = recordType;
      const data = await apiSend<ImportPreviewResponse>(
        "/api/v1/farm/import/preview",
        "POST",
        body,
      );
      setPreview(data);
    } catch (e) {
      setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  async function runCommit(mode: "atomic" | "per_row"): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        format,
        content,
        mode,
        confirm: true,
        accept_overlaps: acceptOverlaps,
        disposable_demo: disposableDemo,
      };
      if (format === "csv") body.record_type = recordType;
      const data = await apiSend<ImportCommitResponse>(
        "/api/v1/farm/import/commit",
        "POST",
        body,
      );
      setResult(data);
      onCommitted();
    } catch (e) {
      setError(e instanceof ApiError ? `${e.message} (code: ${e.code})` : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  const hasProblems =
    preview !== null && (preview.invalid.length > 0 || preview.duplicates.length > 0);
  const hasOverlapWarning = preview?.warnings.some((w) =>
    w.message.includes("overlaps"),
  );

  return (
    <section className="card" aria-labelledby="import-heading">
      <h2 id="import-heading">Import (preview first — nothing is written until you commit)</h2>
      <p className="muted">
        GeoJSON brings field boundaries (validated server-side, acreage computed
        geodesically); CSV brings tabular records. Both preview without
        writing; duplicates, repeat sources and conflicting identifiers are
        reported per row, never silently repaired.
      </p>

      <div className="form-grid">
        <label>
          Format
          <select
            value={format}
            onChange={(e) => {
              setFormat(e.target.value as "geojson" | "csv");
              setPreview(null);
              setResult(null);
            }}
          >
            <option value="geojson">GeoJSON (fields with boundaries)</option>
            <option value="csv">CSV (tabular records)</option>
          </select>
        </label>
        {format === "csv" && (
          <label>
            Record type
            <select
              value={recordType}
              onChange={(e) => {
                setRecordType(e.target.value);
                setPreview(null);
                setResult(null);
              }}
            >
              {RECORD_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Load file (or paste below)
          <input
            ref={fileInput}
            type="file"
            accept={format === "geojson" ? ".geojson,.json" : ".csv,text/csv"}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void loadFile(file);
            }}
          />
        </label>
      </div>

      <label className="stack">
        Content
        <textarea
          rows={8}
          value={content}
          placeholder={`Paste ${format === "geojson" ? "GeoJSON" : "CSV"} here…`}
          onChange={(e) => {
            setContent(e.target.value);
            setPreview(null);
            setResult(null);
          }}
          aria-label={`${format} import content`}
        />
      </label>
      <p className="muted">
        Units are explicit: areas in acres (ac), machine rates in ac/h,
        operator hours in h, task windows ISO-8601 UTC.{" "}
        <button
          type="button"
          className="button small"
          onClick={() => setContent(EXAMPLES[key])}
        >
          Insert documented example
        </button>
      </p>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      <p>
        <button
          type="button"
          className="button"
          disabled={busy || !content.trim()}
          onClick={() => void runPreview()}
        >
          Preview (writes nothing)
        </button>
      </p>

      {preview && (
        <div className="import-preview" data-testid="import-preview">
          <h3>
            Preview: {preview.valid_count} valid of {preview.parsed} parsed —
            writes so far: {preview.writes}
          </h3>
          {preview.repeat_source && (
            <p className="form-error" role="alert">
              This exact content was already committed before — committing it
              again will be recognized as a repeat source and refused.
            </p>
          )}
          {preview.invalid.length > 0 && (
            <>
              <h4>Invalid rows</h4>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Row</th>
                      <th scope="col">Field</th>
                      <th scope="col">Problem</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.invalid.map((issue, i) => (
                      <tr key={i}>
                        <td>{issue.row ?? "—"}</td>
                        <td>{issue.field}</td>
                        <td>{issue.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {preview.duplicates.length > 0 && (
            <>
              <h4>Duplicate identifiers</h4>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Row</th>
                      <th scope="col">Ref</th>
                      <th scope="col">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.duplicates.map((dup, i) => (
                      <tr key={i}>
                        <td>{dup.row ?? "existing"}</td>
                        <td>{dup.ref}</td>
                        <td>{dup.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {preview.warnings.length > 0 && (
            <>
              <h4>Warnings (review before committing)</h4>
              <ul>
                {preview.warnings.map((w, i) => (
                  <li key={i}>
                    {w.ref ? <strong>{w.ref}: </strong> : null}
                    {w.message}
                  </li>
                ))}
              </ul>
            </>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={acceptOverlaps}
              onChange={(e) => setAcceptOverlaps(e.target.checked)}
            />{" "}
            I reviewed the same-season overlap warnings; the overlaps are
            intentional.
          </label>
          <label>
            <input
              type="checkbox"
              checked={disposableDemo}
              onChange={(e) => setDisposableDemo(e.target.checked)}
            />{" "}
            This file is synthetic demo material — mark the imported rows as
            disposable demo data (without this the rows are ordinary records
            that block the demo reset).
          </label>
          <p>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => void runCommit("atomic")}
            >
              Commit all valid rows (atomic — refused if anything is invalid)
            </button>{" "}
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => void runCommit("per_row")}
            >
              Commit valid rows only (per-row results)
            </button>
          </p>
          {hasProblems && (
            <p className="muted">
              Atomic commit is disabled by the invalid/duplicate rows above —
              fix them or use per-row mode. {hasOverlapWarning ? "Overlap rows require the acknowledgement checkbox." : ""}
            </p>
          )}
        </div>
      )}

      {result && (
        <div className="import-result" data-testid="import-result" role="status">
          <h3>Committed: {result.created} rows created</h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Ref</th>
                  <th scope="col">Result</th>
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row) => (
                  <tr key={row.ref}>
                    <td>{row.ref}</td>
                    <td>{row.result}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
