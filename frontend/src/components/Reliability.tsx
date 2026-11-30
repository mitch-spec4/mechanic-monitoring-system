import { useEffect, useState, type FormEvent } from "react";
import { Activity, AlertOctagon, CheckCircle2, Download, FileSpreadsheet, ListChecks, Plus, Power } from "lucide-react";
import {
  addFailureCode,
  downloadInsights,
  failureCodes,
  machineDown,
  reliability as loadReliability,
  setJobFailure,
  updateDowntime,
  updateFailureCode,
} from "../services/api";
import type { DowntimePeriod, EquipmentDetail, FailureCodes, FailureKind, JobDetail, Reliability } from "../services/types";
import { errorMessage, formatDateTime } from "../lib/format";
import { mark, t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";

export const FAILURE_KINDS: [FailureKind, string][] = [
  ["problem", mark("Problem")],
  ["cause", mark("Cause")],
  ["action", mark("Action taken")],
];

/** The company's failure codes, loaded once a screen needs them. */
function useCodes() {
  const [codes, setCodes] = useState<FailureCodes | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    failureCodes()
      .then((data) => live && setCodes(data.codes))
      .catch((problem) => live && setError(errorMessage(problem)));
    return () => {
      live = false;
    };
  }, []);
  return { codes, setCodes, error };
}

const hoursText = (value: number | null) => (value == null ? "–" : t("{hours} h", { hours: value }));

/** "Down since 14:05" with Back up, or "Equipment down" to start a period. Shared by the job and equipment pages. */
function DownControls({ down, onDown, onUp }: { down: DowntimePeriod | null | undefined; onDown: () => Promise<void>; onUp: (id: number) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  return down ? (
    <div className="downNow" role="status">
      <AlertOctagon size={16} />
      <span>{t("Down since {time}", { time: formatDateTime(down.started_at) })}</span>
      <button className="primary-sm" disabled={busy} onClick={() => run(() => onUp(down.id))}>
        <CheckCircle2 size={14} /> {t("Back up")}
      </button>
    </div>
  ) : (
    <button className="secondary" disabled={busy} onClick={() => run(onDown)}>
      <Power size={15} /> {t("Equipment is down")}
    </button>
  );
}

/** On a job: problem, cause and action from the company's list, and the equipment's downtime. */
export function JobFailureCard({ job, onSaved }: { job: JobDetail; onSaved: () => Promise<unknown> | void }) {
  const { codes, error } = useCodes();
  const [busy, setBusy] = useState(false);
  const failure = job.failure;
  if (!failure) return null;
  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (kind: FailureKind) => (form.get(kind) ? Number(form.get(kind)) : null);
    setBusy(true);
    try {
      await setJobFailure(job.id, { problem: value("problem"), cause: value("cause"), action: value("action") });
      toast(t("Failure codes saved"));
      await onSaved();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {job.machine && (
        <div className="jobDowntime">
          <DownControls
            down={job.machine_down}
            onDown={async () => {
              await machineDown(job.machine!.id, { job_id: job.id });
              await onSaved();
            }}
            onUp={async (id) => {
              await updateDowntime(id, { up: true });
              await onSaved();
            }}
          />
        </div>
      )}
      {error && <div className="error">{error}</div>}
      {!codes ? (
        !error && <Loading />
      ) : (
        <form className="form failureForm" onSubmit={save}>
          {FAILURE_KINDS.map(([kind, label]) => (
            <Field key={kind} label={t(label)} optional>
              <select name={kind} defaultValue={failure[kind]?.id ?? ""}>
                <option value="">{t("Not set")}</option>
                {codes[kind]
                  .filter((code) => code.active || code.id === failure[kind]?.id)
                  .map((code) => (
                    <option key={code.id} value={code.id}>
                      {code.label}
                    </option>
                  ))}
              </select>
            </Field>
          ))}
          <button className="secondary" disabled={busy}>
            {t("Save failure codes")}
          </button>
        </form>
      )}
    </>
  );
}

/** On the equipment page: when it went down and came back up. */
export function DowntimeCard({ machine, onChanged }: { machine: EquipmentDetail; onChanged: (downtime: DowntimePeriod[]) => void }) {
  const periods = machine.downtime ?? [];
  const open = periods.find((period) => !period.ended_at);
  return (
    <section className="jobCard" aria-labelledby="equipment-downtime">
      <div className="jobCardHead">
        <h2 id="equipment-downtime">
          <Activity size={16} /> {t("Downtime")}
        </h2>
      </div>
      <DownControls
        down={open}
        onDown={async () => onChanged((await machineDown(machine.id)).downtime)}
        onUp={async (id) => onChanged((await updateDowntime(id, { up: true })).downtime)}
      />
      {periods.length === 0 ? (
        <p className="muted jobEmpty">{t("No downtime recorded. Mark the equipment down when it stops, and back up when it runs again.")}</p>
      ) : (
        <table className="downtimeTable">
          <thead>
            <tr>
              <th>{t("Down since")}</th>
              <th>{t("Back up")}</th>
              <th>{t("Hours")}</th>
            </tr>
          </thead>
          <tbody>
            {periods.map((period) => (
              <tr key={period.id}>
                <td>
                  {formatDateTime(period.started_at)}
                  {period.note && <small className="muted"> · {period.note}</small>}
                </td>
                <td>{period.ended_at ? formatDateTime(period.ended_at) : <strong className="dangerText">{t("Still down")}</strong>}</td>
                <td>{hoursText(period.hours)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Settings: the company's problems, causes and actions. */
export function FailureCodeSettings() {
  const { codes, setCodes, error } = useCodes();
  const [busy, setBusy] = useState(false);
  const change = async (action: () => Promise<{ codes: FailureCodes }>) => {
    setBusy(true);
    try {
      setCodes((await action()).codes);
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="settingsSection" aria-labelledby="settings-failure-codes">
      <h3 id="settings-failure-codes">
        <ListChecks size={16} /> {t("Failure codes")}
      </h3>
      <p className="muted">{t("Technicians pick a problem, a cause and the action taken on each job. The reliability report counts them. Rename a code and jobs that have it show the new name; switch one off to stop it being picked.")}</p>
      {error && <div className="error">{error}</div>}
      {!codes
        ? !error && <Loading />
        : FAILURE_KINDS.map(([kind, label]) => (
            <div key={kind} className="codeGroup">
              <h4>{t(label)}</h4>
              <ul className="codeList">
                {codes[kind].map((code) => (
                  <li key={code.id} className={code.active ? "" : "inactive"}>
                    <input
                      aria-label={t("Name of {label}", { label: code.label })}
                      defaultValue={code.label}
                      maxLength={120}
                      onBlur={(event) => {
                        const value = event.target.value.trim();
                        if (value && value !== code.label) change(() => updateFailureCode(code.id, { label: value }));
                      }}
                    />
                    <button className="listAction" disabled={busy} onClick={() => change(() => updateFailureCode(code.id, { active: !code.active }))}>
                      {code.active ? t("Switch off") : t("Switch on")}
                    </button>
                  </li>
                ))}
              </ul>
              <form
                className="inlineForm"
                onSubmit={(event) => {
                  event.preventDefault();
                  const formElement = event.currentTarget;
                  const value = String(new FormData(formElement).get("label") ?? "").trim();
                  if (!value) return;
                  change(() => addFailureCode(kind, value)).then(() => formElement.reset());
                }}
              >
                <Field wrap className="grow" label={t("Add to {list}", { list: t(label).toLowerCase() })}>
                  <input name="label" maxLength={120} />
                </Field>
                <button className="secondary" disabled={busy}>
                  <Plus size={14} /> {t("Add")}
                </button>
              </form>
            </div>
          ))}
    </section>
  );
}

/** Under Insights, for the same range: downtime, MTBF and MTTR, the top failing equipment, and the commonest causes. */
export function ReliabilityReport({ start, end, onOpenMachine }: { start: string; end: string; onOpenMachine?: (id: number) => void }) {
  const [data, setData] = useState<Reliability | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState<"" | "xlsx" | "pdf">("");
  useEffect(() => {
    let live = true;
    loadReliability(start, end)
      .then((result) => {
        if (!live) return;
        setData(result.reliability);
        setError("");
      })
      .catch((problem) => live && setError(errorMessage(problem)));
    return () => {
      live = false;
    };
  }, [start, end]);
  const save = async (kind: "xlsx" | "pdf") => {
    setSaving(kind);
    try {
      toast(t("Saved {name}", { name: await downloadInsights(kind, start, end, "reliability") }));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setSaving("");
    }
  };
  return (
    <section className="chartPanel insightsPanel wide reliabilityReport" aria-labelledby="reliability-title">
      <div className="chartHeading">
        <h3 id="reliability-title">{t("Reliability")}</h3>
        <span className="insightsExports">
          <button className="secondary" disabled={Boolean(saving) || !data} onClick={() => save("xlsx")}>
            <FileSpreadsheet size={15} /> {saving === "xlsx" ? t("Preparing…") : t("Excel")}
          </button>
          <button className="secondary" disabled={Boolean(saving) || !data} onClick={() => save("pdf")}>
            <Download size={15} /> {saving === "pdf" ? t("Preparing…") : t("PDF")}
          </button>
        </span>
      </div>
      {error && <div className="error">{error}</div>}
      {!data ? (
        !error && <Loading />
      ) : (
        <>
          <dl className="reliabilityTiles">
            <div>
              <dt>{t("Failures")}</dt>
              <dd>{data.totals.failures}</dd>
            </div>
            <div>
              <dt>{t("Downtime")}</dt>
              <dd>{hoursText(data.totals.downtime_hours)}</dd>
            </div>
            <div>
              <dt>{t("Mean time between failures")}</dt>
              <dd>{hoursText(data.totals.mtbf_hours)}</dd>
            </div>
            <div>
              <dt>{t("Mean time to repair")}</dt>
              <dd>{hoursText(data.totals.mttr_hours)}</dd>
            </div>
          </dl>
          <h4>{t("Top failing equipment")}</h4>
          {data.top_failing.length === 0 ? (
            <p className="muted">{t("No downtime recorded in this range.")}</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>{t("Equipment")}</th>
                  <th>{t("Failures")}</th>
                  <th>{t("Downtime")}</th>
                  <th title={t("Mean time between failures")}>{t("MTBF")}</th>
                  <th title={t("Mean time to repair")}>{t("MTTR")}</th>
                </tr>
              </thead>
              <tbody>
                {data.top_failing.map((row) => (
                  <tr key={row.id}>
                    <td>
                      {onOpenMachine ? (
                        <button className="titleLink" onClick={() => onOpenMachine(row.id)}>
                          {row.name}
                        </button>
                      ) : (
                        row.name
                      )}
                      {row.customer && <small className="muted"> · {row.customer}</small>}
                    </td>
                    <td>{row.failures}</td>
                    <td>{hoursText(row.downtime_hours)}</td>
                    <td>{hoursText(row.mtbf_hours)}</td>
                    <td>{hoursText(row.mttr_hours)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data.by_type.length > 0 && (
            <>
              <h4>{t("By equipment type")}</h4>
              <table>
                <thead>
                  <tr>
                    <th>{t("Equipment type")}</th>
                    <th>{t("Failures")}</th>
                    <th>{t("Downtime")}</th>
                    <th>{t("MTBF")}</th>
                    <th>{t("MTTR")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_type.map((row) => (
                    <tr key={row.equipment_type}>
                      <td>{row.equipment_type}</td>
                      <td>{row.failures}</td>
                      <td>{hoursText(row.downtime_hours)}</td>
                      <td>{hoursText(row.mtbf_hours)}</td>
                      <td>{hoursText(row.mttr_hours)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          <div className="reliabilityCauses">
            {(
              [
                [mark("Most common causes"), data.causes],
                [mark("Most common problems"), data.problems],
              ] as const
            ).map(([title, rows]) => (
              <div key={title}>
                <h4>{t(title)}</h4>
                {rows.length === 0 ? (
                  <p className="muted">{t("No completed jobs with failure codes in this range.")}</p>
                ) : (
                  <ol>
                    {rows.map((row) => (
                      <li key={row.label}>
                        {row.label} <b>{row.count}</b>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
