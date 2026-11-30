import { useEffect, useState, type FormEvent } from "react";
import { CalendarPlus, Copy, KeyRound, Plug, Trash2, Webhook } from "lucide-react";
import { addApiKey, addWebhook, calendarLink, deleteWebhook, integrations as loadIntegrations, revokeApiKey, updateWebhook } from "../services/api";
import type { Integrations as Data } from "../services/types";
import { errorMessage, formatDateTime } from "../lib/format";
import { t } from "../i18n";
import { confirmAction, toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";

function copy(text: string) {
  navigator.clipboard
    ?.writeText(text)
    .then(() => toast(t("Copied")))
    .catch(() => {});
}

/** Shown once: a new key, secret or link, with a copy button. */
function OnceBox({ label, value }: { label: string; value: string }) {
  return (
    <div className="onceBox" role="status">
      <strong>{label}</strong>
      <code>{value}</code>
      <button className="secondary" onClick={() => copy(value)}>
        <Copy size={14} /> {t("Copy")}
      </button>
      <small className="muted">{t("Save it now: it won't be shown again.")}</small>
    </div>
  );
}

/** Technicians: a private link to their jobs for Google, Outlook or Apple Calendar. */
export function CalendarLink() {
  const [url, setUrl] = useState("");
  return (
    <section className="settingsSection" aria-labelledby="settings-calendar">
      <h3 id="settings-calendar">
        <CalendarPlus size={16} /> {t("Your jobs in your calendar")}
      </h3>
      <p className="muted">{t("A private link your calendar app subscribes to: Google Calendar (From URL), Outlook (Subscribe from web) or Apple Calendar (New Calendar Subscription). Booked visits show at their time, other jobs on their due date. Making a new link ends the old one.")}</p>
      {url && <OnceBox label={t("Your calendar link")} value={url} />}
      <button
        className="secondary"
        onClick={async () => {
          try {
            setUrl((await calendarLink()).url);
          } catch (problem) {
            toast(errorMessage(problem), "error");
          }
        }}
      >
        {url ? t("Make a new link") : t("Make my calendar link")}
      </button>
    </section>
  );
}

/** Owners: API keys, webhooks, and how to use them. */
export default function Integrations() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const [shown, setShown] = useState<{ label: string; value: string } | null>(null);
  useEffect(() => {
    loadIntegrations()
      .then(setData)
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  const change = async (action: () => Promise<Data & { key?: string; secret?: string }>) => {
    try {
      const next = await action();
      setData(next);
      if (next.key) setShown({ label: t("Your new API key"), value: next.key });
      if (next.secret) setShown({ label: t("Your webhook's signing secret"), value: next.secret });
      return true;
    } catch (problem) {
      toast(errorMessage(problem), "error");
      return false;
    }
  };
  if (error) return <div className="error">{error}</div>;
  if (!data) return <Loading />;

  const addKey = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    if (await change(() => addApiKey(String(form.get("name") ?? ""), form.getAll("scopes").map(String)))) formElement.reset();
  };
  const addHook = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    if (await change(() => addWebhook(String(form.get("url") ?? ""), form.getAll("events").map(String)))) formElement.reset();
  };

  return (
    <section className="integrations">
      {shown && <OnceBox label={shown.label} value={shown.value} />}

      <h2>
        <KeyRound size={18} /> {t("API keys")}
      </h2>
      <ul className="ruleList">
        {data.keys.map((key) => (
          <li key={key.id} className={key.revoked ? "" : "on"}>
            <div>
              <strong>{key.name}</strong>
              <small>
                <code>{keyLabel(key.prefix)}</code> · {key.scopes.join(", ")} ·{" "}
                {key.revoked ? t("Revoked") : key.last_used_at ? t("Last used {time}", { time: formatDateTime(key.last_used_at) }) : t("Not used yet")}
              </small>
            </div>
            {!key.revoked && (
              <button
                className="listAction"
                onClick={async () => {
                  const ok = await confirmAction({ title: t("Revoke {name}?", { name: key.name }), message: t("Anything using it stops working at once."), confirmLabel: t("Revoke"), cancelLabel: t("Keep it"), danger: true });
                  if (ok) change(() => revokeApiKey(key.id));
                }}
              >
                {t("Revoke")}
              </button>
            )}
          </li>
        ))}
      </ul>
      <form className="form integrationForm" onSubmit={addKey}>
        <Field label={t("Name")}>
          <input name="name" maxLength={80} required placeholder={t("e.g. {example}", { example: "ERP sync" })} />
        </Field>
        <fieldset className="mentionPicker">
          <legend>{t("What it can do")}</legend>
          {data.scopes.map((scope) => (
            <label key={scope} className="checkRow">
              <input type="checkbox" name="scopes" value={scope} defaultChecked={scope.endsWith(":read")} /> <code>{scope}</code>
            </label>
          ))}
        </fieldset>
        <button className="secondary">{t("Make API key")}</button>
      </form>

      <h2>
        <Webhook size={18} /> {t("Webhooks")}
      </h2>
      {data.webhooks.map((hook) => (
        <div key={hook.id} className="webhookCard">
          <div className="ruleList">
            <label className="ruleSwitch">
              <input type="checkbox" checked={hook.active} onChange={() => change(() => updateWebhook(hook.id, { active: !hook.active }))} />
              <span className="visuallyHidden">{t("Switch on {name}", { name: hook.url })}</span>
            </label>
            <code>{hook.url}</code>
            <small>{hook.events.join(", ")}</small>
            <button
              className="iconButton"
              aria-label={t("Delete {name}", { name: hook.url })}
              onClick={async () => {
                const ok = await confirmAction({ title: t("Delete {name}?", { name: hook.url }), message: t("Its delivery history goes too."), confirmLabel: t("Delete"), cancelLabel: t("Keep it"), danger: true });
                if (ok) change(() => deleteWebhook(hook.id));
              }}
            >
              <Trash2 size={14} />
            </button>
          </div>
          {hook.recent.length > 0 && (
            <table className="automationLog">
              <tbody>
                {hook.recent.map((delivery) => (
                  <tr key={delivery.id}>
                    <td>{formatDateTime(delivery.created_at)}</td>
                    <td>
                      <code>{delivery.event}</code>
                    </td>
                    <td className={`outcome ${delivery.status === "delivered" ? "done" : delivery.status}`}>
                      {delivery.status === "delivered" ? t("Delivered") : delivery.status === "failed" ? t("Gave up") : t("Will retry")}
                      {delivery.last_error && <small> · {delivery.last_error}</small>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
      <form className="form integrationForm" onSubmit={addHook}>
        <Field label={t("Address")} hint={t("https only, on the public internet.")}>
          <input name="url" type="url" maxLength={500} required />
        </Field>
        <fieldset className="mentionPicker">
          <legend>{t("Events")}</legend>
          {data.events.map((event) => (
            <label key={event} className="checkRow">
              <input type="checkbox" name="events" value={event} defaultChecked /> <code>{event}</code>
            </label>
          ))}
        </fieldset>
        <button className="secondary">{t("Add webhook")}</button>
      </form>

      <h2>
        <Plug size={18} /> {t("How to use the API")}
      </h2>
      <div className="apiDocs">
        <p>{t("Send the key with every request:")}</p>
        <pre>{curlSample(data.api_base)}</pre>
        <table className="automationLog">
          <thead>
            <tr>
              <th>{t("Request")}</th>
              <th>{t("Needs")}</th>
            </tr>
          </thead>
          <tbody>
            {API_ROUTES.map(([route, scope]) => (
              <tr key={route}>
                <td>
                  <code>{route}</code>
                </td>
                <td>
                  <code>{scope}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted">{t("Lists take ?page= and ?per_page= (up to 200), and jobs ?status=. Each key may make 120 requests a minute and 5,000 a day; more get 429. Changes made through the API are in the activity log.")}</p>
        <p>{t("Webhooks are POSTed as JSON with these headers. Check the signature before trusting a delivery:")}</p>
        <pre>{SIGNATURE_SAMPLE}</pre>
        <p className="muted">
          {t("A delivery that doesn't get a 2xx answer within 8 seconds is tried again after 1, 5, 30, 120 and 720 minutes.")} {t("Redirects aren't followed, so give the final address.")}
        </p>
      </div>
    </section>
  );
}

const API_ROUTES: [string, string][] = [
  ["GET /api/v1/jobs", "jobs:read"],
  ["GET /api/v1/jobs/{id}", "jobs:read"],
  ["POST /api/v1/jobs", "jobs:write"],
  ["PATCH /api/v1/jobs/{id}", "jobs:write"],
  ["GET /api/v1/equipment", "equipment:read"],
  ["GET /api/v1/equipment/{id}", "equipment:read"],
  ["GET /api/v1/customers", "customers:read"],
  ["GET /api/v1/customers/{id}", "customers:read"],
  ["GET /api/v1/requests", "requests:read"],
  ["GET /api/v1/requests/{id}", "requests:read"],
];

// Code, not prose: shown as it is in every language.
function curlSample(base: string) {
  return ["curl " + base + "/jobs \\", '  -H "Authorization: Bearer mp_…"'].join("\n");
}
const SIGNATURE_SAMPLE = [
  "X-MechanicPro-Event: job.completed",
  "X-MechanicPro-Timestamp: 1767225600",
  'X-MechanicPro-Signature: sha256=<HMAC-SHA256(secret, timestamp + "." + body)>',
  "",
  "# Python",
  'expected = "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()',
  "hmac.compare_digest(expected, signature)",
].join("\n");

const keyLabel = (prefix: string) => ["mp", prefix, "…"].join("_");
