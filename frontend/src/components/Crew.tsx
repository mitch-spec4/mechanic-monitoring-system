import { useEffect, useState, type FormEvent } from "react";
import { AtSign, Users } from "lucide-react";
import { colleagues as loadColleagues, mechanics as loadMechanics, setJobCrew } from "../services/api";
import type { Colleague, JobDetail, Mechanic, Person } from "../services/types";
import { errorMessage } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";

/** "Ann (lead), Ben, Cy": the lead and crew of a job, for lists and the job page. */
export function crewNames(lead: string | null | undefined, crew: Person[] | undefined) {
  const names = (crew ?? []).map((person) => person.name).filter(Boolean) as string[];
  if (!names.length) return lead || "";
  return [lead ? t("{name} (lead)", { name: lead }) : null, ...names].filter(Boolean).join(", ");
}

/** A manager picks the technicians who work with the lead. */
export function CrewEditor({ job, onSaved }: { job: JobDetail; onSaved: () => Promise<unknown> }) {
  const [team, setTeam] = useState<Mechanic[] | null>(null);
  const [picked, setPicked] = useState<number[]>(job.crew.map((person) => person.id));
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    loadMechanics()
      .then((data) => setTeam(data.mechanics))
      .catch(() => setTeam([]));
  }, []);
  useEffect(() => setPicked(job.crew.map((person) => person.id)), [job.crew]);

  if (!job.mechanic) return <p className="muted">{t("Assign a lead technician before adding a crew.")}</p>;
  const others = (team ?? []).filter((person) => person.id !== job.mechanic?.id);
  if (team && !others.length) return <p className="muted">{t("Invite more technicians to work in crews.")}</p>;
  const toggle = (id: number) => setPicked((now) => (now.includes(id) ? now.filter((other) => other !== id) : [...now, id]));
  const changed = picked.length !== job.crew.length || picked.some((id) => !job.crew.some((person) => person.id === id));

  return (
    <form
      className="crewEditor"
      onSubmit={async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        setBusy(true);
        try {
          await setJobCrew(job.id, picked);
          await onSaved();
          toast(t("Crew saved"));
        } catch (error) {
          toast(errorMessage(error), "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      <fieldset>
        <legend>{t("Working with {name}", { name: job.mechanic.name || t("the lead") })}</legend>
        {others.map((person) => (
          <label key={person.id} className="checkRow">
            <input type="checkbox" checked={picked.includes(person.id)} onChange={() => toggle(person.id)} />
            {person.name}
          </label>
        ))}
      </fieldset>
      <button className="secondary" disabled={busy || !changed || !team}>
        <Users size={15} /> {t("Save crew")}
      </button>
    </form>
  );
}

let colleagueCache: Promise<Colleague[]> | null = null;

/** Managers and technicians who can be @mentioned (loaded once). */
function useColleagues() {
  const [people, setPeople] = useState<Colleague[]>([]);
  useEffect(() => {
    colleagueCache ??= loadColleagues()
      .then((data) => data.colleagues)
      .catch(() => {
        colleagueCache = null;
        return [];
      });
    let live = true;
    colleagueCache.then((found) => live && setPeople(found));
    return () => {
      live = false;
    };
  }, []);
  return people;
}

type NoteProps = {
  label: string;
  placeholder: string;
  busy: boolean;
  onAdd: (note: string, mentions: number[]) => Promise<unknown>;
};

/** A staff note, with colleagues to @mention: each one ticked is notified. */
export function MentionNoteForm({ label, placeholder, busy, onAdd }: NoteProps) {
  const people = useColleagues();
  const [mentions, setMentions] = useState<number[]>([]);
  const toggle = (person: Colleague) => setMentions((now) => (now.includes(person.id) ? now.filter((id) => id !== person.id) : [...now, person.id]));

  return (
    <form
      className="mentionNoteForm"
      onSubmit={async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const formElement = event.currentTarget;
        const note = String(new FormData(formElement).get("note") || "").trim();
        if (!note) return;
        await onAdd(note, mentions);
        formElement.reset();
        setMentions([]);
      }}
    >
      <div className="inlineForm noteForm">
        <Field wrap className="grow" label={label}>
          <input name="note" placeholder={placeholder} maxLength={2000} />
        </Field>
        <button className="secondary" disabled={busy}>
          {t("Add note")}
        </button>
      </div>
      {people.length > 0 && (
        <fieldset className="mentionPicker">
          <legend>
            <AtSign size={13} /> {t("Notify")}
          </legend>
          {people.map((person) => (
            <label key={person.id} className={`mentionChip${mentions.includes(person.id) ? " on" : ""}`}>
              <input type="checkbox" checked={mentions.includes(person.id)} onChange={() => toggle(person)} />@{person.name}
            </label>
          ))}
        </fieldset>
      )}
    </form>
  );
}
