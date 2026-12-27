import { pushKey, pushOn } from "../services/api";

/** Job alerts on this phone (Web Push), shown by sw.ts. The server's side is backend/app/services/push.py. */
export const canAlert = () => import.meta.env.PROD && "PushManager" in window && "Notification" in window;

const subscription = async () => (canAlert() ? (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription() : null);

export const alertsOn = async () => !!(await subscription());

/** The app opened, or the password changed: alerts here are for the person signed in now. */
export async function keepAlerts() {
  const found = await subscription();
  if (found) await pushOn(found.toJSON());
}

/** Asks the person first. False when they (or the phone) say no. */
export async function turnOnAlerts() {
  if ((await Notification.requestPermission()) !== "granted") return false;
  const [{ pushManager }, { key }] = await Promise.all([navigator.serviceWorker.ready, pushKey()]);
  await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  await keepAlerts();
  return true;
}

/** Also at sign-out. Works with no signal; the server hears of it from the push service. */
export const turnOffAlerts = async () => void (await subscription())?.unsubscribe();
