import { useEffect, useState } from "react";
import { MessageSquareText } from "lucide-react";
import { saveSms, smsOptOut, smsUsage, type User } from "../services/api";
import type { SmsUsage } from "../services/types";
import { errorMessage, formatDateTime } from "../lib/format";
import { mark, t } from "../i18n";
import { toast } from "./Feedback";
import { Loading } from "./States";

const KINDS: Record<string, string> = { reminder: mark("Visit reminder"), on_the_way: mark("On the way"), service_due: mark("Service due") };
const STATUSES: Record<string, string> = { sent: mark("Sent"), skipped: mark("Held back"), failed: mark("Failed") };
// Why a text was held back, as the server records it (a provider's own error is shown as it is).
const REASONS: Record<string, string> = {
  "Opted out": mark("Opted out"),
  "No phone number that can be texted": mark("No phone number that can be texted"),
  "Demo company": mark("Demo company"),
  "Monthly limit reached": mark("Monthly limit reached"),
};

/** Managers: text messages on or off, the month's use against the plan's cap, and the last ones. */
export function SmsSettings() {
  const [usage, setUsage] = useState<SmsUsage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    smsUsage()
      .then((data) => setUsage(data.sms))
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  const toggle = async () => {
    if (!usage) return;
    const next = !usage.enabled;
    // Ticked at once; put back if the server says no.
    setUsage({ ...usage, enabled: next });
    try {
      setUsage((await saveSms(next)).sms);
      toast(next ? t("Text messages switched on") : t("Text messages switched off"));
    } catch (problem) {
      setUsage(usage);
      toast(errorMessage(problem), "error");
    }
  };
  return (
    <section className="settingsSection" aria-labelledby="settings-sms">
      <h3 id="settings-sms">
        <MessageSquareText size={16} /> {t("Text messages")}
      </h3>
      <p className="muted">{t("Customers get a text the day before a booked visit, when the technician is on the way, and when planned maintenance comes due, in their language. Customers can opt out.")}</p>
      {error && <div className="error">{error}</div>}
      {!usage ? (
        !error && <Loading />
      ) : (
        <>
          <label className="checkRow">
            <input type="checkbox" checked={usage.enabled} onChange={toggle} /> {t("Send text messages to customers")}
          </label>
          <p>
            <strong>{t("{used} of {limit} this month", { used: usage.used, limit: usage.limit })}</strong>
            {usage.backend === "log" && <small className="muted"> · {t("Not set up to send yet: messages are only written to the server log.")}</small>}
          </p>
          {usage.recent.length > 0 && (
            <table className="automationLog">
              <thead>
                <tr>
                  <th>{t("When")}</th>
                  <th>{t("Customer")}</th>
                  <th>{t("Message")}</th>
                  <th>{t("Result")}</th>
                </tr>
              </thead>
              <tbody>
                {usage.recent.map((message) => (
                  <tr key={message.id}>
                    <td>{formatDateTime(message.created_at)}</td>
                    <td>{message.customer ?? "–"}</td>
                    <td>
                      <small className="muted">{t(KINDS[message.kind] ?? message.kind)}</small>
                      <br />
                      {message.body}
                    </td>
                    <td className={`outcome ${message.status === "sent" ? "done" : message.status}`}>
                      {t(STATUSES[message.status] ?? message.status)}
                      {message.detail && <small> · {REASONS[message.detail] ? t(REASONS[message.detail]) : message.detail}</small>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

/** Customers: stop (or start again) getting text messages. */
export function SmsOptOut({ user }: { user: User }) {
  const [optedOut, setOptedOut] = useState<boolean | null>(null);
  useEffect(() => {
    setOptedOut(Boolean(user.sms_opt_out));
  }, [user.sms_opt_out]);
  if (optedOut === null) return null;
  return (
    <section className="settingsSection" aria-labelledby="settings-sms-opt-out">
      <h3 id="settings-sms-opt-out">
        <MessageSquareText size={16} /> {t("Text messages")}
      </h3>
      <label className="checkRow">
        <input
          type="checkbox"
          checked={!optedOut}
          onChange={async () => {
            try {
              setOptedOut((await smsOptOut(!optedOut)).opt_out);
            } catch (problem) {
              toast(errorMessage(problem), "error");
            }
          }}
        />{" "}
        {t("Text me visit reminders and updates")}
      </label>
    </section>
  );
}
