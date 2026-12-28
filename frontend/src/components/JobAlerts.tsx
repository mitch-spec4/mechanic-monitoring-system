import { useEffect, useState } from "react";
import { BellRing, X } from "lucide-react";
import { errorMessage } from "../lib/format";
import { alertsOn, canAlert, turnOffAlerts, turnOnAlerts } from "../lib/push";
import { installed, onIphone } from "../offline/pwa";
import { t } from "../i18n";
import { toast } from "./Feedback";
import { useDismissed } from "./Offline";

const blocked = () => t("Notifications are blocked. Allow them for MechanicPro in this phone's settings.");

/** Turn alerts on or off here, saying what went wrong. Answers whether they're on. */
async function change(on: boolean) {
  try {
    if (!on) await turnOffAlerts();
    else if (await turnOnAlerts()) toast(t("Job alerts are on for this phone."));
    else toast(blocked(), "error");
  } catch (problem) {
    toast(errorMessage(problem), "error");
  }
  return alertsOn();
}

/** The offer on a technician's home screen, until they answer it. */
export function JobAlertsCard() {
  const [dismissed, close] = useDismissed("mechanicpro:alerts-dismissed");
  const [asked, setAsked] = useState(() => !canAlert() || Notification.permission !== "default");
  if (dismissed || asked) return null;
  return (
    <section className="installCard" aria-label={t("Job alerts")}>
      <span className="installIcon">
        <BellRing size={20} />
      </span>
      <div>
        <strong>{t("Get an alert when you're given a job")}</strong>
        <p>{t("This phone tells you about new and cancelled jobs, even with the app closed.")}</p>
      </div>
      <div className="installActions">
        <button className="primary" onClick={() => void change(true).then(() => setAsked(Notification.permission !== "default"))}>
          {t("Turn on")}
        </button>
        <button className="iconButton" onClick={close} aria-label={t("Not now")}>
          <X size={16} />
        </button>
      </div>
    </section>
  );
}

/** The switch in Settings. */
export function JobAlertsSetting() {
  const [on, setOn] = useState(false);
  useEffect(() => void alertsOn().then(setOn), []);
  const iphoneTab = onIphone() && !installed();
  return (
    <section className="settingsSection" aria-labelledby="settings-alerts">
      <h3 id="settings-alerts">
        <BellRing size={16} /> {t("Job alerts")}
      </h3>
      <p className="muted">{t("This phone tells you about new and cancelled jobs, even with the app closed.")}</p>
      {canAlert() ? (
        <label className="checkRow">
          <input type="checkbox" checked={on} onChange={(event) => void change(event.target.checked).then(setOn)} /> {t("Alert me on this phone")}
        </label>
      ) : (
        <p>{iphoneTab ? t("On an iPhone: tap Share, then Add to Home Screen, and turn this on in the app you open from there.") : t("Job alerts don't work in this browser.")}</p>
      )}
    </section>
  );
}
