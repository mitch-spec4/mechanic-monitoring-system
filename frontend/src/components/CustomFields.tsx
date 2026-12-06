import { useEffect, useState, type FormEvent } from "react";
import { Plus, SlidersHorizontal, Tags } from "lucide-react";
import { addCustomField, addCustomStatus, addUsualStatuses, customConfig, updateCustomField, updateCustomStatus } from "../services/api";
import type { CustomConfig, CustomEntity, CustomFieldValue, CustomKind, JobDetail } from "../services/types";
import { errorMessage, formatDate } from "../lib/format";
import { mark, t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";

const ENTITIES: [CustomEntity, string][] = [
  ["job", mark("Jobs")],
  ["equipment", mark("Equipment")],
  ["customer", mark("Customers")],
];
const KINDS: [CustomKind, string][] = [
  ["text", mark("Text")],
  ["number", mark("Number")],
  ["date", mark("Date")],
  ["choice", mark("Choice")],
];

let configCache: Promise<CustomConfig> | null = null;
/** The company's fields and statuses (loaded once; Settings refreshes it). */
export function useCustomConfig(enabled = true) {
  const [config, setConfig] = useState<CustomConfig | null>(null);
  useEffect(() => {
    if (!enabled) return;
    configCache ??= customConfig().catch((problem) => {
      configCache = null;
      throw problem;
    });
    let live = true;
    configCache.then((found) => live && setConfig(found)).catch(() => {});
    return () => {
      live = false;
    };
  }, [enabled]);
  return config;
}

function shown(field: CustomFieldValue) {
  if (field.value == null || field.value === "") return "–";
  return field.kind === "date" ? formatDate(String(field.value)) : String(field.value);
}

/** A record's custom fields: read for everyone who gets them, edited by managers. */
export function CustomFieldsCard({ fields, editable, onSave }: { fields: CustomFieldValue[]; editable: boolean; onSave: (custom: Record<string, string | null>) => Promise<unknown> }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!fields.length) return null;
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const custom: Record<string, string | null> = {};
    for (const field of fields) custom[String(field.id)] = String(form.get(`custom-${field.id}`) ?? "").trim() || null;
    setBusy(true);
    try {
      await onSave(custom);
      setEditing(false);
      toast(t("Saved"));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="jobCard customFieldsCard" aria-labelledby="custom-fields-title">
      <div className="jobCardHead">
        <h2 id="custom-fields-title">
          <Tags size={16} /> {t("More details")}
        </h2>
        {editable && !editing && (
          <button className="listAction" onClick={() => setEditing(true)}>
            {t("Edit")}
          </button>
        )}
      </div>
      {editing ? (
        <form className="form" onSubmit={submit}>
          {fields.map((field) => (
            <Field key={field.id} label={field.label} optional>
              {field.kind === "choice" ? (
                <select name={`custom-${field.id}`} defaultValue={field.value == null ? "" : String(field.value)}>
                  <option value="">–</option>
                  {field.options.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  name={`custom-${field.id}`}
                  type={field.kind === "number" ? "number" : field.kind === "date" ? "date" : "text"}
                  step={field.kind === "number" ? "any" : undefined}
                  maxLength={field.kind === "text" ? 500 : undefined}
                  defaultValue={field.value == null ? "" : String(field.value)}
                />
              )}
            </Field>
          ))}
          <div className="row">
            <button className="primary" disabled={busy}>
              {t("Save")}
            </button>
            <button type="button" className="secondary" onClick={() => setEditing(false)}>
              {t("Cancel")}
            </button>
          </div>
        </form>
      ) : (
        <dl className="customFieldList">
          {fields.map((field) => (
            <div key={field.id}>
              <dt>{field.label}</dt>
              <dd>{shown(field)}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

/** The company's own name for the job's stage, picked from those that fit its status. */
export function CustomStatusPicker({ job, onPick }: { job: JobDetail; onPick: (id: number | null) => Promise<unknown> }) {
  const config = useCustomConfig();
  const fitting = (config?.statuses ?? []).filter((status) => status.active && status.core_status === job.status);
  if (!fitting.length && !job.custom_status) return null;
  return (
    <label className="customStatusPicker">
      <span>{t("Stage")}</span>
      <select
        value={job.custom_status?.id ?? ""}
        onChange={(event) => onPick(event.target.value ? Number(event.target.value) : null).catch((problem) => toast(errorMessage(problem), "error"))}
      >
        <option value="">{t(job.status)}</option>
        {fitting.map((status) => (
          <option key={status.id} value={status.id}>
            {status.name}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Filters for a list by its choice fields ("Shift: Night"). */
export function CustomFieldFilters({ entity, value, onChange }: { entity: CustomEntity; value: Record<string, string>; onChange: (next: Record<string, string>) => void }) {
  const config = useCustomConfig();
  const fields = (config?.fields ?? []).filter((field) => field.entity === entity && field.active && field.kind === "choice");
  if (!fields.length) return null;
  return (
    <div className="customFilters" role="group" aria-label={t("Filter by custom fields")}>
      <SlidersHorizontal size={14} />
      {fields.map((field) => (
        <label key={field.id}>
          {field.label}
          <select
            value={value[`field_${field.id}`] ?? ""}
            onChange={(event) => {
              const next = { ...value };
              if (event.target.value) next[`field_${field.id}`] = event.target.value;
              else delete next[`field_${field.id}`];
              onChange(next);
            }}
          >
            <option value="">{t("Any")}</option>
            {field.options.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
      ))}
    </div>
  );
}

/** Settings: the company's custom fields and statuses. */
export function CustomSettings() {
  const [config, setConfig] = useState<CustomConfig | null>(null);
  const [error, setError] = useState("");
  const [kind, setKind] = useState<CustomKind>("text");
  useEffect(() => {
    customConfig()
      .then(setConfig)
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  const change = async (action: () => Promise<CustomConfig>) => {
    try {
      const next = await action();
      setConfig(next);
      configCache = Promise.resolve(next);
      return true;
    } catch (problem) {
      toast(errorMessage(problem), "error");
      return false;
    }
  };
  const addField = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const ok = await change(() =>
      addCustomField({
        entity: String(form.get("entity")) as CustomEntity,
        label: String(form.get("label") ?? ""),
        kind,
        options: kind === "choice" ? String(form.get("options") ?? "").split(",").map((item) => item.trim()).filter(Boolean) : [],
        customer_visible: form.get("customer_visible") === "on",
      }),
    );
    if (ok) formElement.reset();
  };
  const addStatus = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const ok = await change(() => addCustomStatus({ name: String(form.get("name") ?? ""), core_status: String(form.get("core_status")) }));
    if (ok) formElement.reset();
  };
  return (
    <section className="settingsSection" aria-labelledby="settings-custom">
      <h3 id="settings-custom">
        <Tags size={16} /> {t("Custom fields and statuses")}
      </h3>
      <p className="muted">{t("Add your own fields to jobs, equipment and customers, and your own names for a job's stages. Each custom status is a stage of one of the usual statuses, so reports keep counting the usual ones.")}</p>
      {error && <div className="error">{error}</div>}
      {!config ? (
        !error && <Loading />
      ) : (
        <>
          {ENTITIES.map(([entity, label]) => {
            const fields = config.fields.filter((field) => field.entity === entity);
            return (
              <div key={entity} className="codeGroup">
                <h4>{t(label)}</h4>
                {fields.length === 0 ? (
                  <p className="muted small">{t("No custom fields yet.")}</p>
                ) : (
                  <ul className="codeList">
                    {fields.map((field) => (
                      <li key={field.id} className={field.active ? "" : "inactive"}>
                        <input
                          aria-label={t("Name of {label}", { label: field.label })}
                          defaultValue={field.label}
                          maxLength={80}
                          onBlur={(event) => {
                            const value = event.target.value.trim();
                            if (value && value !== field.label) change(() => updateCustomField(field.id, { label: value }));
                          }}
                        />
                        <small>
                          {t(KINDS.find(([key]) => key === field.kind)?.[1] ?? field.kind)}
                          {field.options.length ? `: ${field.options.join(", ")}` : ""}
                          {field.customer_visible ? ` · ${t("Customers see it")}` : ""}
                        </small>
                        <button className="listAction" onClick={() => change(() => updateCustomField(field.id, { active: !field.active }))}>
                          {field.active ? t("Switch off") : t("Switch on")}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
          <form className="form customFieldAdd" onSubmit={addField}>
            <div className="row">
              <Field label={t("Add a field to")}>
                <select name="entity" defaultValue="job">
                  {ENTITIES.map(([key, label]) => (
                    <option key={key} value={key}>
                      {t(label)}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t("Kind")}>
                <select value={kind} onChange={(event) => setKind(event.target.value as CustomKind)}>
                  {KINDS.map(([key, label]) => (
                    <option key={key} value={key}>
                      {t(label)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label={t("Label")}>
              <input name="label" maxLength={80} required placeholder={t("e.g. {example}", { example: t("PO number") })} />
            </Field>
            {kind === "choice" && (
              <Field label={t("Choices")} hint={t("Separated by commas")}>
                <input name="options" required placeholder={t("e.g. {example}", { example: t("Day, Night") })} />
              </Field>
            )}
            <label className="checkRow">
              <input type="checkbox" name="customer_visible" /> {t("Customers can see it")}
            </label>
            <button className="secondary">
              <Plus size={14} /> {t("Add field")}
            </button>
          </form>

          <div className="codeGroup">
            <h4>{t("Custom statuses")}</h4>
            <button className="secondary" type="button" onClick={() => change(addUsualStatuses)}>
              {t("Add the usual stages")}
            </button>
            <p className="muted">{t("Pending approval, Waiting for customer, Waiting for external service. Rename or switch off any of them afterwards.")}</p>
            <ul className="codeList">
              {config.statuses.map((status) => (
                <li key={status.id} className={status.active ? "" : "inactive"}>
                  <input
                    aria-label={t("Name of {label}", { label: status.name })}
                    defaultValue={status.name}
                    maxLength={60}
                    onBlur={(event) => {
                      const value = event.target.value.trim();
                      if (value && value !== status.name) change(() => updateCustomStatus(status.id, { name: value }));
                    }}
                  />
                  <small>{t("A stage of {status}", { status: t(status.core_status) })}</small>
                  <button className="listAction" onClick={() => change(() => updateCustomStatus(status.id, { active: !status.active }))}>
                    {status.active ? t("Switch off") : t("Switch on")}
                  </button>
                </li>
              ))}
            </ul>
            <form className="inlineForm" onSubmit={addStatus}>
              <Field wrap className="grow" label={t("New status")}>
                <input name="name" maxLength={60} required placeholder={t("e.g. {example}", { example: t("Waiting for parts") })} />
              </Field>
              <Field wrap label={t("A stage of")}>
                <select name="core_status" defaultValue="Paused">
                  {config.core_statuses
                    .filter((status) => status !== "Completed" && status !== "Cancelled")
                    .map((status) => (
                      <option key={status} value={status}>
                        {t(status)}
                      </option>
                    ))}
                </select>
              </Field>
              <button className="secondary">
                <Plus size={14} /> {t("Add")}
              </button>
            </form>
          </div>
        </>
      )}
    </section>
  );
}
