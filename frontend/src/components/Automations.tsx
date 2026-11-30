import { useEffect, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2, Zap } from "lucide-react";
import { automations as loadAutomations, createAutomation, customers as loadCustomers, deleteAutomation, mechanics as loadMechanics, updateAutomation } from "../services/api";
import type { AutomationOptions, AutomationRule, AutomationRun, CustomerSummary, Mechanic } from "../services/types";
import { errorMessage, formatDateTime } from "../lib/format";
import { mark, t } from "../i18n";
import { confirmAction, toast } from "./Feedback";
import Field from "./Field";
import Modal from "./Modal";
import { Loading } from "./States";

const OUTCOMES: Record<AutomationRun["outcome"], string> = { done: mark("Done"), skipped: mark("Held back"), failed: mark("Failed") };
const PLACEHOLDERS = "{job}, {customer}, {equipment}, {technician}, {status}, {due_date}, {company}, {app_link}";

type Data = { rules: AutomationRule[]; log: AutomationRun[] };

/** Managers: "when this happens, do that" rules from fixed lists, and the log of every run. */
export default function Automations() {
  const [data, setData] = useState<Data | null>(null);
  const [options, setOptions] = useState<AutomationOptions | null>(null);
  const [editing, setEditing] = useState<AutomationRule | "new" | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    loadAutomations()
      .then((result) => {
        setData({ rules: result.rules, log: result.log });
        setOptions(result.options);
      })
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  const label = (list: "triggers" | "actions", key: string) => options?.[list].find((item) => item.key === key)?.label ?? key;
  const change = async (action: () => Promise<Data>) => {
    try {
      setData(await action());
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const remove = async (rule: AutomationRule) => {
    const ok = await confirmAction({
      title: t("Delete {name}?", { name: rule.name }),
      message: t("Its log lines stay."),
      confirmLabel: t("Delete"),
      cancelLabel: t("Keep it"),
      danger: true,
    });
    if (ok) change(() => deleteAutomation(rule.id));
  };

  if (error) return <div className="error">{error}</div>;
  if (!data || !options) return <Loading />;
  return (
    <section className="automations" aria-labelledby="automations-title">
      <div className="jobCardHead">
        <h2 id="automations-title">
          <Zap size={18} /> {t("Automations")}
        </h2>
        <button className="primary-sm" onClick={() => setEditing("new")}>
          <Plus size={14} /> {t("New rule")}
        </button>
      </div>
      <p className="muted">{t("When something happens, do something: from fixed lists, no code. Ready-made rules start switched off. Things a rule does never set off other rules, and each company runs at most 200 an hour.")}</p>
      <ul className="ruleList">
        {data.rules.map((rule) => (
          <li key={rule.id} className={rule.enabled ? "on" : ""}>
            <label className="ruleSwitch">
              <input type="checkbox" checked={rule.enabled} onChange={() => change(() => updateAutomation(rule.id, { enabled: !rule.enabled }))} />
              <span className="visuallyHidden">{rule.enabled ? t("Switch off {name}", { name: rule.name }) : t("Switch on {name}", { name: rule.name })}</span>
            </label>
            <div>
              <strong>{rule.name}</strong>
              <small>
                {t("When: {trigger}", { trigger: label("triggers", rule.trigger) })} · {t("Then: {action}", { action: label("actions", rule.action) })}
              </small>
            </div>
            <button className="iconButton" aria-label={t("Edit {name}", { name: rule.name })} onClick={() => setEditing(rule)}>
              <Pencil size={14} />
            </button>
            <button className="iconButton" aria-label={t("Delete {name}", { name: rule.name })} onClick={() => remove(rule)}>
              <Trash2 size={14} />
            </button>
          </li>
        ))}
      </ul>

      <h3>{t("What ran")}</h3>
      {data.log.length === 0 ? (
        <p className="muted">{t("Nothing has run yet.")}</p>
      ) : (
        <table className="automationLog">
          <thead>
            <tr>
              <th>{t("When")}</th>
              <th>{t("Rule")}</th>
              <th>{t("Result")}</th>
            </tr>
          </thead>
          <tbody>
            {data.log.map((run) => (
              <tr key={run.id}>
                <td>{formatDateTime(run.created_at)}</td>
                <td>{run.rule ?? t("Deleted rule")}</td>
                <td className={`outcome ${run.outcome}`}>
                  {t(OUTCOMES[run.outcome])}
                  {run.detail && <small> · {run.detail}</small>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && (
        <RuleEditor
          rule={editing === "new" ? null : editing}
          options={options}
          onClose={() => setEditing(null)}
          onSaved={(next) => {
            setData(next);
            setEditing(null);
            toast(t("Rule saved"));
          }}
        />
      )}
    </section>
  );
}

type EditorProps = { rule: AutomationRule | null; options: AutomationOptions; onClose: () => void; onSaved: (data: Data) => void };

function RuleEditor({ rule, options, onClose, onSaved }: EditorProps) {
  const [trigger, setTrigger] = useState(rule?.trigger ?? "job_created");
  const [action, setAction] = useState(rule?.action ?? "notify_role");
  const [team, setTeam] = useState<Mechanic[]>([]);
  const [clients, setClients] = useState<CustomerSummary[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    loadMechanics()
      .then((result) => setTeam(result.mechanics))
      .catch(() => {});
    loadCustomers()
      .then((result) => setClients(result.customers))
      .catch(() => {});
  }, []);
  const params = rule?.params ?? {};
  const conditions = rule?.conditions ?? {};
  const messaged = ["email_customer", "email_staff", "notify_role"].includes(action);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "").trim();
    const payload = {
      name: value("name"),
      trigger,
      action,
      enabled: form.get("enabled") === "on",
      conditions: {
        job_type: value("job_type") || null,
        equipment_type: value("equipment_type") || null,
        priority: value("priority") || null,
        customer_id: value("customer_id") ? Number(value("customer_id")) : null,
      },
      params: {
        ...(messaged ? { message: value("message") } : {}),
        ...(action === "email_staff" || action === "notify_role" ? { to: value("to") } : {}),
        ...(action === "assign_technician" ? { mechanic_id: Number(value("mechanic_id")) } : {}),
        ...(action === "change_status" ? { status: value("status") } : {}),
      },
    };
    setBusy(true);
    setError("");
    try {
      onSaved(rule ? await updateAutomation(rule.id, payload) : await createAutomation(payload));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={rule ? t("Edit rule") : t("New rule")} icon={<Zap size={20} />} onClose={onClose}>
      <form className="form form-upgraded ruleEditor" onSubmit={submit}>
        {error && <div className="error">{error}</div>}
        <Field label={t("Name")}>
          <input name="name" defaultValue={rule?.name ?? ""} maxLength={120} required />
        </Field>
        <Field label={t("When")}>
          <select value={trigger} onChange={(event) => setTrigger(event.target.value)}>
            {options.triggers.map((item) => (
              <option key={item.key} value={item.key}>
                {item.label}
              </option>
            ))}
          </select>
        </Field>
        <fieldset className="ruleConditions">
          <legend>{t("Only if (leave empty for any)")}</legend>
          <div className="row">
            <Field label={t("Job type")} optional>
              <input name="job_type" defaultValue={conditions.job_type ?? ""} maxLength={80} />
            </Field>
            <Field label={t("Equipment type")} optional>
              <input name="equipment_type" defaultValue={conditions.equipment_type ?? ""} maxLength={80} />
            </Field>
          </div>
          <div className="row">
            <Field label={t("Priority")} optional>
              <select name="priority" defaultValue={conditions.priority ?? ""}>
                <option value="">{t("Any")}</option>
                {options.priorities.map((priority) => (
                  <option key={priority} value={priority}>
                    {t(priority)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label={t("Customer")} optional>
              <select name="customer_id" defaultValue={conditions.customer_id ?? ""}>
                <option value="">{t("Any")}</option>
                {clients.map((client) => (
                  <option key={client.id} value={client.id}>
                    {client.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        </fieldset>
        <Field label={t("Then")}>
          <select value={action} onChange={(event) => setAction(event.target.value)}>
            {options.actions.map((item) => (
              <option key={item.key} value={item.key}>
                {item.label}
              </option>
            ))}
          </select>
        </Field>
        {(action === "email_staff" || action === "notify_role") && (
          <Field label={t("Who")}>
            <select name="to" defaultValue={params.to ?? "managers"}>
              {options.recipients.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label}
                </option>
              ))}
            </select>
          </Field>
        )}
        {messaged && (
          <Field label={t("Message")} hint={t("You can use: {placeholders}", { placeholders: PLACEHOLDERS })}>
            <textarea name="message" rows={3} maxLength={1000} defaultValue={params.message ?? ""} required />
          </Field>
        )}
        {action === "assign_technician" && (
          <Field label={t("Technician")}>
            <select name="mechanic_id" defaultValue={params.mechanic_id ?? ""} required>
              <option value="">{t("Choose…")}</option>
              {team.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </Field>
        )}
        {action === "change_status" && (
          <Field label={t("Status")}>
            <select name="status" defaultValue={params.status ?? options.statuses[0]}>
              {options.statuses.map((status) => (
                <option key={status} value={status}>
                  {t(status)}
                </option>
              ))}
            </select>
          </Field>
        )}
        <label className="checkRow">
          <input type="checkbox" name="enabled" defaultChecked={rule?.enabled ?? true} /> {t("Switched on")}
        </label>
        <button className="primary" disabled={busy}>
          {t("Save rule")}
        </button>
      </form>
    </Modal>
  );
}
