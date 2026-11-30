import { useEffect, useState, type FormEvent } from "react";
import { ExternalLink, Star } from "lucide-react";
import { feedbackPage, sendFeedback, type FeedbackPage } from "../services/api";
import { errorMessage, formatDate } from "../lib/format";
import { t } from "../i18n";
import Field from "../components/Field";
import { Loading } from "../components/States";
import LanguagePicker from "../components/LanguagePicker";

const SCORES = [1, 2, 3, 4, 5];

/** The customer's "How did we do?" page, from the link in their email. No sign-in: the link is
 *  the key, and it works once. */
export default function Feedback({ token }: { token: string }) {
  const [page, setPage] = useState<FeedbackPage | null>(null);
  const [error, setError] = useState("");
  const [rating, setRating] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    feedbackPage(token)
      .then((data) => setPage(data.feedback))
      .catch((problem) => setError(errorMessage(problem)));
  }, [token]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!rating) {
      setError(t("Choose a rating from 1 to 5"));
      return;
    }
    setError("");
    setBusy(true);
    try {
      const comment = String(new FormData(event.currentTarget).get("comment") || "").trim();
      setPage((await sendFeedback(token, rating, comment)).feedback);
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login feedbackPage">
      <section className="loginCard" aria-live="polite">
        <div className="brand">
          🔧 <span>MECHANIC</span>PRO
        </div>
        {!page && !error && <Loading />}
        {!page && error && (
          <>
            <h1>{t("That link didn't work")}</h1>
            <div className="error" role="alert">
              {error}
            </div>
          </>
        )}
        {page && !page.answered && (
          <form onSubmit={submit}>
            <h1>{t("How did we do?")}</h1>
            <p className="muted">
              {page.technician
                ? t("{company} worked on {job} on {date}, with {name}.", { company: page.company, job: page.job, date: formatDate(page.completed_at), name: page.technician })
                : t("{company} worked on {job} on {date}.", { company: page.company, job: page.job, date: formatDate(page.completed_at) })}
            </p>
            <fieldset className="ratingPicker">
              <legend>{t("Your rating")}</legend>
              {SCORES.map((score) => (
                <label key={score} className={score <= rating ? "on" : ""}>
                  <input type="radio" name="rating" value={score} checked={rating === score} onChange={() => setRating(score)} />
                  <Star size={30} fill={score <= rating ? "currentColor" : "none"} aria-hidden="true" />
                  <span className="visuallyHidden">{t("{count} out of 5", { count: score })}</span>
                </label>
              ))}
            </fieldset>
            <Field label={t("Anything to add?")} optional>
              <textarea name="comment" rows={4} maxLength={2000} placeholder={t("What went well, or what we could do better")} />
            </Field>
            {error && (
              <div className="error" role="alert">
                {error}
              </div>
            )}
            <button className="primary" disabled={busy}>
              {busy ? t("Sending…") : t("Send rating")}
            </button>
          </form>
        )}
        {page?.answered && (
          <>
            <h1>{t("Thank you")}</h1>
            <div className="success" role="status">
              {page.rating ? t("You rated {job} {rating}/5. {company} has your feedback.", { job: page.job, rating: page.rating, company: page.company }) : t("Thanks, you've already rated this job.")}
            </div>
            {page.review_link && (
              <>
                <p>{t("Glad it went well! Would you share it in a public review too? It helps others find {company}.", { company: page.company })}</p>
                <a className="primary buttonLink" href={page.review_link} target="_blank" rel="noopener noreferrer">
                  <ExternalLink size={16} /> {t("Write a public review")}
                </a>
              </>
            )}
          </>
        )}
        <LanguagePicker className="loginLanguage" />
      </section>
    </main>
  );
}
