import { useEffect, useState, type DragEvent, type FormEvent } from "react";
import { Award, CalendarRange, ChevronLeft, ChevronRight, Lightbulb, Lock, Trash2 } from "lucide-react";
import {
  addTechnicianSkill,
  deleteTechnicianSkill,
  jobSuggestions,
  mechanics as loadMechanics,
  openJobs,
  technicianSkills,
  updateJob,
} from "../services/api";
import type { Job, JobDetail, Mechanic, Suggestions, TechnicianSkill } from "../services/types";
import { errorMessage, formatDate, formatTime, toZoneInput } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";

const today = () => toZoneInput(new Date()).slice(0, 10);
function addDays(day: string, days: number) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
/** The Monday of the week a day is in. */
function monday(day: string) {
  const weekday = (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;
  return addDays(day, -weekday);
}
const isExpired = (skill: TechnicianSkill) => Boolean(skill.expires_on && skill.expires_on < today());
const expiresSoon = (skill: TechnicianSkill) => Boolean(skill.expires_on && !isExpired(skill) && skill.expires_on <= addDays(today(), 30));

/** A technician's skills and certificates: managers add and remove them; technicians see their own. */
export function SkillsEditor({ userId, editable }: { userId: number; editable: boolean }) {
  const [skills, setSkills] = useState<TechnicianSkill[] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    technicianSkills(userId)
      .then((data) => live && setSkills(data.skills))
      .catch(() => live && setSkills([]));
    return () => {
      live = false;
    };
  }, [userId]);
  const change = async (action: () => Promise<{ skills: TechnicianSkill[] }>) => {
    setBusy(true);
    try {
      setSkills((await action()).skills);
      return true;
    } catch (problem) {
      toast(errorMessage(problem), "error");
      return false;
    } finally {
      setBusy(false);
    }
  };
  const add = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const expires = String(form.get("expires_on") ?? "");
    const reference = String(form.get("reference") ?? "").trim();
    const saved = await change(() =>
      addTechnicianSkill(userId, { name: String(form.get("name") ?? ""), ...(expires ? { expires_on: expires } : {}), ...(reference ? { reference } : {}) }),
    );
    if (saved) formElement.reset();
  };
  if (!skills) return <Loading />;
  return (
    <div className="skillsEditor">
      {skills.length === 0 ? (
        <p className="muted">{t("No skills or certificates recorded yet.")}</p>
      ) : (
        <ul className="skillList">
          {skills.map((skill) => (
            <li key={skill.id} className={isExpired(skill) ? "expired" : expiresSoon(skill) ? "soon" : ""}>
              <Award size={14} />
              <span>
                <strong>{skill.name}</strong>
                {skill.reference && <small> · {skill.reference}</small>}
                {skill.expires_on && (
                  <small>
                    {" · "}
                    {isExpired(skill) ? t("Expired {date}", { date: formatDate(skill.expires_on) }) : t("Expires {date}", { date: formatDate(skill.expires_on) })}
                  </small>
                )}
              </span>
              {editable && (
                <button
                  className="iconButton"
                  disabled={busy}
                  aria-label={t("Remove {name}", { name: skill.name })}
                  onClick={() => change(() => deleteTechnicianSkill(skill.id))}
                >
                  <Trash2 size={14} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {editable && (
        <form className="form skillAdd" onSubmit={add}>
          <div className="row">
            <Field label={t("Skill or certificate")}>
              <input name="name" maxLength={80} required placeholder={t("e.g. {example}", { example: t("Electrical") })} />
            </Field>
            <Field label={t("Expires on")} optional>
              <input name="expires_on" type="date" />
            </Field>
          </div>
          <Field label={t("Certificate number or issuer")} optional>
            <input name="reference" maxLength={120} />
          </Field>
          <button className="secondary" disabled={busy}>
            {t("Add skill")}
          </button>
        </form>
      )}
    </div>
  );
}

/** On a job, for managers: technicians ranked by skills, availability, distance and workload. */
export function SuggestionsCard({ job, onAssigned }: { job: JobDetail; onAssigned: () => Promise<unknown> | void }) {
  const [data, setData] = useState<Suggestions | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    jobSuggestions(job.id)
      .then((result) => live && setData(result.suggestions))
      .catch((problem) => live && setError(errorMessage(problem)));
    return () => {
      live = false;
    };
  }, [job.id, job.mechanic?.id]);
  const assign = async (id: number) => {
    setBusy(true);
    try {
      const { warning } = await updateJob(job.id, { mechanic_id: id });
      toast(t("Technician assigned"));
      if (warning) toast(warning, "info");
      await onAssigned();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setBusy(false);
    }
  };
  if (error) return <div className="error">{error}</div>;
  if (!data) return <Loading />;
  const reassignable = ["Pending", "Assigned", "Accepted", "Paused"].includes(job.status);
  return (
    <div className="suggestions">
      <p className="muted">
        {data.required_skills.length
          ? t("Needs: {skills}", { skills: data.required_skills.join(", ") })
          : t("This job needs no particular skill. Add skills to its job type or service to rank by them.")}
      </p>
      <ol className="suggestionList">
        {data.technicians.slice(0, 5).map((row, index) => (
          <li key={row.id} className={row.missing_skills.length ? "lacking" : ""}>
            <div>
              <strong>
                {index === 0 && !row.missing_skills.length && <span className="bestPick">{t("Best match")}</span>} {row.name}
              </strong>
              <small>{row.reasons.join(" · ")}</small>
            </div>
            {reassignable &&
              (job.mechanic?.id === row.id ? (
                <span className="muted small">{t("Assigned")}</span>
              ) : (
                <button className="listAction" disabled={busy} onClick={() => assign(row.id)}>
                  {t("Assign")}
                </button>
              ))}
          </li>
        ))}
      </ol>
    </div>
  );
}

/** The day a job sits on in the schedule: its booked visit's day, else its due date. */
function jobDay(job: Job) {
  return job.scheduled_start ? toZoneInput(new Date(job.scheduled_start)).slice(0, 10) : job.due_date;
}

/**
 * Managers: the week's open jobs by technician and day. Drag a job to another day or technician to
 * move it (its due date and who has it); the arrows move it a day without a mouse. Visits a
 * customer booked keep their time: move those from the request.
 */
export default function Schedule({ onOpenJob = () => {} }: { onOpenJob?: (id: number) => void }) {
  const [week, setWeek] = useState(() => monday(today()));
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [team, setTeam] = useState<Mechanic[]>([]);
  const [dragging, setDragging] = useState<number | null>(null);
  const [error, setError] = useState("");
  const load = () =>
    Promise.all([openJobs(), loadMechanics()])
      .then(([jobData, people]) => {
        setJobs(jobData.jobs);
        setTeam(people.mechanics);
        setError("");
      })
      .catch((problem) => setError(errorMessage(problem)));
  useEffect(() => {
    load();
  }, []);
  const days = Array.from({ length: 7 }, (_, index) => addDays(week, index));
  const move = async (job: Job, day: string, mechanicId: number | null) => {
    if (job.scheduled_start) {
      toast(t("A booked visit keeps the time the customer picked. Move it from the request."), "info");
      return;
    }
    if (jobDay(job) === day && job.mechanic_id === mechanicId) return;
    try {
      const { warning } = await updateJob(job.id, { due_date: day, ...(mechanicId !== job.mechanic_id ? { mechanic_id: mechanicId } : {}) });
      toast(t("{title} moved to {date}", { title: job.title, date: formatDate(day) }));
      if (warning) toast(warning, "info");
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
    load();
  };
  const drop = (event: DragEvent<HTMLElement>, day: string, mechanicId: number | null) => {
    event.preventDefault();
    const job = jobs?.find((item) => item.id === Number(event.dataTransfer.getData("text/plain")));
    setDragging(null);
    if (job) move(job, day, mechanicId);
  };
  const rows: { id: number | null; name: string }[] = [...team.map((person) => ({ id: person.id, name: person.name })), { id: null, name: t("Not assigned") }];
  const inWeek = (jobs ?? []).filter((job) => {
    const day = jobDay(job);
    return day && day >= days[0] && day <= days[6];
  });
  const undated = (jobs ?? []).filter((job) => !jobDay(job));

  return (
    <section className="schedule" aria-labelledby="schedule-title">
      <div className="scheduleHead">
        <h2 id="schedule-title">
          <CalendarRange size={18} /> {t("Week of {date}", { date: formatDate(week) })}
        </h2>
        <div className="scheduleNav">
          <button className="secondary" onClick={() => setWeek(addDays(week, -7))} aria-label={t("Previous week")}>
            <ChevronLeft size={16} className="flipInRtl" />
          </button>
          <button className="secondary" onClick={() => setWeek(monday(today()))}>
            {t("This week")}
          </button>
          <button className="secondary" onClick={() => setWeek(addDays(week, 7))} aria-label={t("Next week")}>
            <ChevronRight size={16} className="flipInRtl" />
          </button>
        </div>
      </div>
      <p className="muted">{t("Drag a job to another day or technician to move it, or use its arrows. Booked visits keep their time.")}</p>
      {error && <div className="error">{error}</div>}
      {!jobs ? (
        !error && <Loading />
      ) : (
        <div className="scheduleScroll">
          <table className="scheduleGrid">
            <thead>
              <tr>
                <th scope="col">{t("Technician")}</th>
                {days.map((day) => (
                  <th key={day} scope="col" className={day === today() ? "today" : ""}>
                    {formatDate(day)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id ?? "none"}>
                  <th scope="row">{row.name}</th>
                  {days.map((day) => (
                    <td
                      key={day}
                      className={dragging ? "dropTarget" : ""}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={(event) => drop(event, day, row.id)}
                    >
                      {inWeek
                        .filter((job) => jobDay(job) === day && job.mechanic_id === row.id)
                        .map((job) => (
                          <article
                            key={job.id}
                            className={`scheduleJob ${job.scheduled_start ? "booked" : ""}`}
                            draggable={!job.scheduled_start}
                            onDragStart={(event) => {
                              event.dataTransfer.setData("text/plain", String(job.id));
                              setDragging(job.id);
                            }}
                            onDragEnd={() => setDragging(null)}
                          >
                            <button className="titleLink" onClick={() => onOpenJob(job.id)}>
                              {job.title}
                            </button>
                            <small>
                              {job.scheduled_start ? (
                                <>
                                  <Lock size={10} /> {formatTime(job.scheduled_start)}
                                </>
                              ) : (
                                t(job.status)
                              )}
                              {(job.crew?.length ?? 0) > 0 && ` · ${t("+{count} crew", { count: job.crew?.length ?? 0 })}`}
                            </small>
                            {!job.scheduled_start && (
                              <span className="scheduleArrows">
                                <button aria-label={t("Move {title} a day earlier", { title: job.title })} onClick={() => move(job, addDays(day, -1), job.mechanic_id)}>
                                  <ChevronLeft size={12} className="flipInRtl" />
                                </button>
                                <button aria-label={t("Move {title} a day later", { title: job.title })} onClick={() => move(job, addDays(day, 1), job.mechanic_id)}>
                                  <ChevronRight size={12} className="flipInRtl" />
                                </button>
                              </span>
                            )}
                          </article>
                        ))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {undated.length > 0 && (
        <div className="scheduleUndated">
          <h3>
            <Lightbulb size={14} /> {t("No date yet ({count})", { count: undated.length })}
          </h3>
          <ul>
            {undated.map((job) => (
              <li
                key={job.id}
                draggable
                className="scheduleJob"
                onDragStart={(event) => {
                  event.dataTransfer.setData("text/plain", String(job.id));
                  setDragging(job.id);
                }}
                onDragEnd={() => setDragging(null)}
              >
                <button className="titleLink" onClick={() => onOpenJob(job.id)}>
                  {job.title}
                </button>
                <button className="listAction" onClick={() => move(job, today(), job.mechanic_id)}>
                  {t("Today")}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
