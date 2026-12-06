import { useEffect, useState, type FormEvent } from "react";
import { Sparkles } from "lucide-react";
import { askAssistant, assistantSettings, saveAssistant, type AssistantSettings as Settings } from "../services/api";
import { errorMessage } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import { Loading } from "./States";

const MAX = 500;

/** Technicians and managers: ask a short question about the job. The answer is shown as plain text. */
export function JobAssistant({ jobId }: { jobId: number }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || !question.trim()) return;
    setBusy(true);
    setError("");
    try {
      setAnswer((await askAssistant(jobId, question)).answer);
    } catch (problem) {
      setAnswer("");
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="assistantForm">
      <label>
        {t("Question")}
        <textarea value={question} maxLength={MAX} rows={2} onChange={(event) => setQuestion(event.target.value)} placeholder={t("What should I check before starting?")} />
      </label>
      <button className="secondary" disabled={busy || !question.trim()}>
        {busy ? t("Thinking…") : t("Ask")}
      </button>
      {error && <div className="error">{error}</div>}
      {answer && <p className="assistantAnswer">{answer}</p>}
      <p className="muted small">{t("Answers come from an AI and can be wrong. Check them before you rely on them.")}</p>
    </form>
  );
}

/** Managers: the assistant on or off, and the month's use against the cap. */
export function AssistantSettings() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    assistantSettings()
      .then((data) => setSettings(data.assistant))
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  const toggle = async () => {
    if (!settings) return;
    const before = settings;
    setSettings({ ...settings, enabled: !settings.enabled });
    try {
      setSettings((await saveAssistant(!before.enabled)).assistant);
      toast(before.enabled ? t("Assistant switched off") : t("Assistant switched on"));
    } catch (problem) {
      setSettings(before);
      toast(errorMessage(problem), "error");
    }
  };
  return (
    <section className="settingsSection" aria-labelledby="settings-assistant">
      <h3 id="settings-assistant">
        <Sparkles size={16} /> {t("Assistant")}
      </h3>
      <p className="muted">{t("Technicians and managers can ask a question about a job and get a short answer. The job's details are sent to an AI service to answer it.")}</p>
      {error && <div className="error">{error}</div>}
      {!settings ? (
        !error && <Loading />
      ) : (
        <>
          <label className="checkRow">
            <input type="checkbox" checked={settings.enabled} onChange={toggle} /> {t("Let my team ask the assistant")}
          </label>
          <p>
            <strong>{t("{used} of {limit} this month", { used: settings.used, limit: settings.cap })}</strong>
            {!settings.configured && <small className="muted"> · {t("Not set up on the server yet, so it will not answer.")}</small>}
          </p>
        </>
      )}
    </section>
  );
}
