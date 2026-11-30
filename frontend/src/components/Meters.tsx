import { useState, type FormEvent } from "react";
import { Gauge, Plus, Power } from "lucide-react";
import { addReading, createMeter, updateMeter, type User } from "../services/api";
import type { EquipmentDetail, JobMeter, Meter, MeterReading, MeterUnit } from "../services/types";
import { errorMessage, formatDate, formatDateTime } from "../lib/format";
import { can } from "../lib/plan";
import { mark, t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";

export const METER_UNITS: Record<MeterUnit, string> = { hours: mark("hours"), km: mark("km"), miles: mark("miles"), cycles: mark("cycles") };

/** "1,250.5 hours" */
export function readingText(value: string | null, meter?: Pick<Meter, "unit">) {
  if (value == null) return t("No reading yet");
  const number = Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
  return meter ? `${number} ${t(METER_UNITS[meter.unit])}` : number;
}

/** A reading, with "it was reset" for a meter that was replaced or zeroed. Shared by the equipment
 *  page and the worksheet. */
function ReadingForm({ meter, jobId, onSaved }: { meter: JobMeter; jobId?: number; onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy(true);
    setError("");
    try {
      await addReading(meter.id, {
        value: String(form.get("value") ?? ""),
        reset: form.get("reset") === "on",
        note: String(form.get("note") ?? "").trim() || undefined,
        job_id: jobId,
      });
      formElement.reset();
      toast(t("Reading saved"));
      onSaved();
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="readingForm" onSubmit={submit}>
      <div className="inlineForm">
        <Field wrap className="grow" label={t("New reading ({unit})", { unit: t(METER_UNITS[meter.unit]) })}>
          <input name="value" type="number" inputMode="decimal" min={0} step="any" required placeholder={meter.current ?? "0"} />
        </Field>
        <button className="secondary" disabled={busy}>
          {t("Save reading")}
        </button>
      </div>
      <details className="readingMore">
        <summary>{t("Meter replaced or reset?")}</summary>
        <label className="checkRow">
          <input type="checkbox" name="reset" /> {t("This reading is after a reset (it may be lower than the last one)")}
        </label>
        <Field label={t("Note")} optional>
          <input name="note" maxLength={200} placeholder={t("e.g. {example}", { example: t("New hour meter fitted") })} />
        </Field>
      </details>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </form>
  );
}

/** The readings over time as a line, broken at each reset; every point has its value on hover and
 *  focus, and the same readings are in the table under it. One series, so no legend. */
function ReadingChart({ meter }: { meter: Meter }) {
  const points = [...meter.readings].reverse();
  if (points.length < 2) return null;
  const width = 320;
  const height = 120;
  const pad = 8;
  const times = points.map((point) => new Date(point.reading_at).getTime());
  const values = points.map((point) => Number(point.value));
  const [first, last] = [Math.min(...times), Math.max(...times)];
  const [low, high] = [Math.min(...values), Math.max(...values)];
  const x = (time: number) => pad + (last === first ? 0.5 : (time - first) / (last - first)) * (width - pad * 2);
  const y = (value: number) => height - pad - (high === low ? 0.5 : (value - low) / (high - low)) * (height - pad * 2);
  // A reset starts a new line: the drop isn't use.
  const segments: MeterReading[][] = [];
  points.forEach((point) => {
    if (point.is_reset || !segments.length) segments.push([point]);
    else segments[segments.length - 1].push(point);
  });
  const unit = t(METER_UNITS[meter.unit]);
  return (
    // Time runs left to right in every language.
    <figure className="readingChart" dir="ltr">
      <div className="readingChartPlot">
        <div className="readingAxis" aria-hidden="true">
          <span>{readingText(String(high))}</span>
          <span>{readingText(String(low))}</span>
        </div>
        <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={t("{meter} readings over time", { meter: meter.name })}>
          <line className="readingGrid" x1={pad} x2={width - pad} y1={height - pad} y2={height - pad} />
          {segments.map((segment, index) => (
            <polyline
              key={index}
              className="readingLine"
              points={segment.map((point) => `${x(new Date(point.reading_at).getTime())},${y(Number(point.value))}`).join(" ")}
            />
          ))}
        </svg>
        {/* Points are HTML so they stay round however wide the line stretches. */}
        <div className="readingDots">
          {points.map((point) => {
            const label = `${readingText(point.value)} ${unit} · ${formatDateTime(point.reading_at)}${point.is_reset ? ` · ${t("reset")}` : ""}`;
            return (
              <span
                key={point.id}
                className={`readingDot${point.is_reset ? " reset" : ""}`}
                style={{ left: `${(x(new Date(point.reading_at).getTime()) / width) * 100}%`, top: `${(y(Number(point.value)) / height) * 100}%` }}
                tabIndex={0}
                aria-label={label}
              >
                <span className="readingTip" role="tooltip">
                  {label}
                </span>
              </span>
            );
          })}
        </div>
      </div>
      <figcaption className="readingDates" aria-hidden="true">
        <span>{formatDate(points[0].reading_at)}</span>
        <span>{formatDate(points[points.length - 1].reading_at)}</span>
      </figcaption>
    </figure>
  );
}

function ReadingTable({ meter }: { meter: Meter }) {
  if (!meter.readings.length) return null;
  return (
    <details className="chartTable">
      <summary>{t("All readings ({count})", { count: meter.readings.length })}</summary>
      <table>
        <thead>
          <tr>
            <th>{t("When")}</th>
            <th>{t("Reading")}</th>
            <th>{t("By")}</th>
          </tr>
        </thead>
        <tbody>
          {meter.readings.map((reading) => (
            <tr key={reading.id}>
              <td>{formatDateTime(reading.reading_at)}</td>
              <td>
                {readingText(reading.value, meter)}
                {reading.is_reset && <em className="readingReset"> · {t("reset")}</em>}
                {reading.note && <small className="muted"> · {reading.note}</small>}
              </td>
              <td>{reading.recorded_by || "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

/** The equipment's meters: the latest reading, the history as a chart and a table, a form for a
 *  new reading (staff), and for managers adding and switching off meters. */
type CardProps = { machine: EquipmentDetail; user: User; onChanged: (machine: EquipmentDetail) => void; onReload: () => void };

export function MetersCard({ machine, user, onChanged, onReload }: CardProps) {
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const manage = machine.can_edit && can(user, "maintenance");
  const record = machine.can_record_readings && can(user, "maintenance");

  const add = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      onChanged((await createMeter(machine.id, { name: String(form.get("name") ?? ""), unit: String(form.get("unit")) as MeterUnit })).machine);
      setAdding(false);
      toast(t("Meter added"));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (meter: Meter) => {
    try {
      onChanged((await updateMeter(meter.id, { active: !meter.active })).machine);
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };

  return (
    <section className="jobCard wide" aria-labelledby="equipment-meters">
      <div className="jobCardHead">
        <h2 id="equipment-meters">
          <Gauge size={16} /> {t("Meters")}
        </h2>
        {manage && !adding && (
          <button className="primary-sm" onClick={() => setAdding(true)}>
            <Plus size={14} /> {t("Add meter")}
          </button>
        )}
      </div>
      {adding && (
        <form className="inlineForm meterAdd" onSubmit={add}>
          <Field wrap className="grow" label={t("Meter name")}>
            <input name="name" maxLength={80} required placeholder={t("e.g. {example}", { example: t("Engine hours") })} />
          </Field>
          <Field wrap label={t("Unit")}>
            <select name="unit" defaultValue="hours">
              {machine.meter_units.map((unit) => (
                <option key={unit} value={unit}>
                  {t(METER_UNITS[unit])}
                </option>
              ))}
            </select>
          </Field>
          <button className="primary" disabled={busy}>
            {t("Add meter")}
          </button>
          <button type="button" className="secondary" onClick={() => setAdding(false)}>
            {t("Cancel")}
          </button>
        </form>
      )}
      {machine.meters.length === 0 && !adding && (
        <p className="muted jobEmpty">{t("Track engine hours, kilometres or cycles here, and plan maintenance by reading (every 250 hours, say).")}</p>
      )}
      <ul className="meterList">
        {machine.meters.map((meter) => (
          <li key={meter.id} className={meter.active ? "" : "inactive"}>
            <div className="meterHead">
              <div>
                <strong>{meter.name}</strong>
                <small>
                  {readingText(meter.current, meter)}
                  {meter.current_at && ` · ${formatDate(meter.current_at)}`}
                  {!meter.active && ` · ${t("Switched off")}`}
                </small>
              </div>
              {manage && (
                <button className="listAction" onClick={() => toggle(meter)}>
                  <Power size={12} /> {meter.active ? t("Switch off") : t("Switch on")}
                </button>
              )}
            </div>
            <ReadingChart meter={meter} />
            {record && meter.active && <ReadingForm meter={meter} onSaved={onReload} />}
            <ReadingTable meter={meter} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** On a job's worksheet: the equipment's meters, to record readings during the visit. */
export function JobMeters({ meters, jobId, onSaved }: { meters: JobMeter[]; jobId: number; onSaved: () => void }) {
  return (
    <ul className="meterList">
      {meters.map((meter) => (
        <li key={meter.id}>
          <div className="meterHead">
            <div>
              <strong>{meter.name}</strong>
              <small>
                {t("Last: {reading}", { reading: readingText(meter.current, meter) })}
                {meter.current_at && ` · ${formatDate(meter.current_at)}`}
              </small>
            </div>
          </div>
          <ReadingForm meter={meter} jobId={jobId} onSaved={onSaved} />
        </li>
      ))}
    </ul>
  );
}
