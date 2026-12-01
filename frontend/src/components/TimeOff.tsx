import { useCallback, useEffect, useState, type FormEvent } from "react";
import { addTimeOff, removeTimeOff, timeOffList, type TimeOffRow, type User } from "../services/api";
import type { Mechanic } from "../services/types";
import { errorMessage, formatDate } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";

/** Days a technician is away. Managers record them for anyone; a technician for themselves. Suggestions rank someone away last. */
export default function TimeOff({ user, people }: { user: User; people: Mechanic[] }) {
  const [rows, setRows] = useState<TimeOffRow[]>([]);
  const [form, setForm] = useState({ user_id: "", start_on: "", end_on: "", reason: "" });
  const load = useCallback(() => {
    timeOffList().then((data) => setRows(data.time_off)).catch((problem) => toast(errorMessage(problem), "error"));
  }, []);
  useEffect(load, [load]);
  const boss = user.role === "boss";
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await addTimeOff({ ...(boss ? { user_id: Number(form.user_id) } : {}), start_on: form.start_on, end_on: form.end_on || form.start_on, reason: form.reason });
      setForm({ user_id: "", start_on: "", end_on: "", reason: "" });
      load();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  return (
    <section className="settingsSection" aria-labelledby="time-off-title">
      <h3 id="time-off-title">{t("Days away")}</h3>
      <p className="muted">{t("Leave, training or sick days. A technician who is away is ranked last for jobs on those days, and assigning one shows a warning.")}</p>
      {rows.length > 0 && (
        <ul className="ruleList">
          {rows.map((row) => (
            <li key={row.id}>
              <div>
                <strong>{row.name}</strong> <small>{formatDate(row.start_on)} – {formatDate(row.end_on)}{row.reason ? ` · ${row.reason}` : ""}</small>
              </div>
              <button className="listAction danger" onClick={() => removeTimeOff(row.id).then(load).catch((problem) => toast(errorMessage(problem), "error"))}>
                {t("Remove")}
              </button>
            </li>
          ))}
        </ul>
      )}
      <form className="form" onSubmit={submit}>
        {boss && (
          <Field label={t("Who is away")}>
            <select value={form.user_id} onChange={(event) => setForm({ ...form, user_id: event.target.value })} required>
              <option value="">{t("Choose a technician")}</option>
              {people.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label={t("First day")}>
          <input type="date" value={form.start_on} onChange={(event) => setForm({ ...form, start_on: event.target.value })} required />
        </Field>
        <Field label={t("Last day")} optional>
          <input type="date" value={form.end_on} onChange={(event) => setForm({ ...form, end_on: event.target.value })} />
        </Field>
        <Field label={t("Reason")} optional>
          <input value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} maxLength={120} />
        </Field>
        <button className="secondary">{t("Add days away")}</button>
      </form>
    </section>
  );
}
