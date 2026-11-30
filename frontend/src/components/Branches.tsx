import { useEffect, useState, type FormEvent } from "react";
import { Building, Plus, Trash2 } from "lucide-react";
import {
  addBranch,
  assignToBranch,
  branches as loadBranches,
  compareBranches,
  customers as loadCustomers,
  deleteBranch,
  mechanics as loadMechanics,
  updateBranch,
  users as loadUsers,
  viewBranch,
  viewedBranch,
  DATA_CHANGED_EVENT,
  type User,
} from "../services/api";
import type { BranchComparison, BranchSummary, CustomerSummary, Mechanic } from "../services/types";
import { errorMessage, toZoneInput } from "../lib/format";
import { can } from "../lib/plan";
import { t } from "../i18n";
import { confirmAction, toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";

type Staff = { id: number; name: string; role: string; branch_id: number | null };

/** Owners: "All branches" or one of them, for every screen (sent with each request). */
export function BranchSwitcher({ user }: { user: User }) {
  const [list, setList] = useState<BranchSummary[]>([]);
  useEffect(() => {
    if (user.role !== "boss" || user.branch_id || !can(user, "branches")) return;
    const load = () =>
      loadBranches()
        .then((data) => setList(data.branches))
        .catch(() => {});
    load();
    // A branch added or renamed shows here at once.
    window.addEventListener(DATA_CHANGED_EVENT, load);
    return () => window.removeEventListener(DATA_CHANGED_EVENT, load);
  }, [user.id]);
  if (list.length < 2) return null;
  return (
    <label className="branchSwitcher">
      <Building size={14} />
      <span className="visuallyHidden">{t("Branch")}</span>
      <select
        value={viewedBranch() ?? ""}
        onChange={(event) => {
          viewBranch(event.target.value ? Number(event.target.value) : null);
          window.location.reload();
        }}
      >
        <option value="">{t("All branches")}</option>
        {list.map((branch) => (
          <option key={branch.id} value={branch.id}>
            {branch.name}
          </option>
        ))}
      </select>
    </label>
  );
}

const today = () => toZoneInput(new Date()).slice(0, 10);
function daysAgo(days: number) {
  const date = new Date(`${today()}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() - days);
  return date.toISOString().slice(0, 10);
}

/** Owners: the branches, who and what is in each, and how they compare. */
export default function Branches({ user }: { user: User }) {
  const [list, setList] = useState<BranchSummary[] | null>(null);
  const [owner, setOwner] = useState(false);
  const [team, setTeam] = useState<Mechanic[]>([]);
  const [staff, setStaff] = useState<Staff[]>([]);
  const [clients, setClients] = useState<CustomerSummary[]>([]);
  const [comparison, setComparison] = useState<BranchComparison[] | null>(null);
  const [error, setError] = useState("");
  const load = () =>
    loadBranches()
      .then((data) => {
        setList(data.branches);
        setOwner(data.owner);
        if (!data.owner) return;
        loadMechanics().then((result) => setTeam(result.mechanics)).catch(() => {});
        loadUsers().then((result) => setStaff(result.users.filter((person) => person.role === "boss"))).catch(() => {});
        loadCustomers().then((result) => setClients(result.customers)).catch(() => {});
        compareBranches(daysAgo(29), today()).then((result) => setComparison(result.branches)).catch(() => {});
      })
      .catch((problem) => setError(errorMessage(problem)));
  useEffect(() => {
    load();
  }, []);
  const change = async (action: () => Promise<unknown>, done?: string) => {
    try {
      await action();
      if (done) toast(done);
      load();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const add = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    await change(() => addBranch({ name: String(form.get("name") ?? ""), address: String(form.get("address") ?? "") || undefined }), t("Branch added"));
    formElement.reset();
  };

  if (error) return <div className="error">{error}</div>;
  if (!list) return <Loading />;
  if (!owner) {
    return (
      <section className="branches">
        <p className="muted">{t("You manage {branch}. You see its technicians, customers, equipment and jobs.", { branch: list[0]?.name ?? "" })}</p>
      </section>
    );
  }
  const byBranch = (id: number | null) => list.find((branch) => branch.id === id)?.name ?? t("Main branch");
  const move = (kind: "technician" | "manager" | "customer", id: number, value: string) =>
    change(
      () => (value === "owner" ? assignToBranch(list[0].id, { kind, id, owner: true }) : assignToBranch(Number(value), { kind, id })),
      t("Moved"),
    );

  return (
    <section className="branches" aria-labelledby="branches-title">
      <h2 id="branches-title">
        <Building size={18} /> {t("Branches")}
      </h2>
      <p className="muted">{t("Technicians, customers, equipment and jobs each belong to a branch. A manager given a branch sees only that branch; owners see them all and pick one in the side bar.")}</p>
      <table className="branchTable">
        <thead>
          <tr>
            <th>{t("Branch")}</th>
            <th>{t("Technicians")}</th>
            <th>{t("Customers")}</th>
            <th>{t("Equipment")}</th>
            <th>{t("Open jobs")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {list.map((branch) => (
            <tr key={branch.id}>
              <td>
                <input
                  aria-label={t("Name of {label}", { label: branch.name })}
                  defaultValue={branch.name}
                  maxLength={100}
                  onBlur={(event) => {
                    const value = event.target.value.trim();
                    if (value && value !== branch.name) change(() => updateBranch(branch.id, { name: value }));
                  }}
                />
                {branch.is_default && <small className="muted"> {t("(default)")}</small>}
              </td>
              <td>{branch.technicians}</td>
              <td>{branch.customers}</td>
              <td>{branch.equipment}</td>
              <td>{branch.open_jobs}</td>
              <td>
                {!branch.is_default && (
                  <button
                    className="iconButton"
                    aria-label={t("Delete {name}", { name: branch.name })}
                    onClick={async () => {
                      const ok = await confirmAction({ title: t("Delete {name}?", { name: branch.name }), message: t("Only an empty branch can be deleted."), confirmLabel: t("Delete"), cancelLabel: t("Keep it"), danger: true });
                      if (ok) change(() => deleteBranch(branch.id), t("Branch deleted"));
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="inlineForm branchAdd" onSubmit={add}>
        <Field wrap className="grow" label={t("New branch")}>
          <input name="name" maxLength={100} required placeholder={t("e.g. {example}", { example: "Mombasa" })} />
        </Field>
        <Field wrap className="grow" label={t("Address")} optional>
          <input name="address" maxLength={200} />
        </Field>
        <button className="secondary">
          <Plus size={14} /> {t("Add branch")}
        </button>
      </form>

      <h3>{t("Who and what is where")}</h3>
      <div className="branchAssign">
        <div>
          <h4>{t("Managers")}</h4>
          {staff.map((person) => (
            <label key={person.id}>
              {person.name}
              <select value={person.branch_id ?? "owner"} onChange={(event) => move("manager", person.id, event.target.value)} disabled={person.id === user.id}>
                <option value="owner">{t("Owner (every branch)")}</option>
                {list.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {t("Manages {branch}", { branch: branch.name })}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <div>
          <h4>{t("Technicians")}</h4>
          {team.map((person) => (
            <label key={person.id}>
              {person.name}
              <select value={person.branch_id ?? list.find((branch) => branch.is_default)?.id ?? ""} onChange={(event) => move("technician", person.id, event.target.value)}>
                {list.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {branch.name}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <div>
          <h4>{t("Customers")}</h4>
          <p className="muted small">{t("Their equipment and unfinished jobs move with them.")}</p>
          {clients.map((client) => (
            <label key={client.id}>
              {client.name}
              <select value={client.branch_id ?? list.find((branch) => branch.is_default)?.id ?? ""} onChange={(event) => move("customer", client.id, event.target.value)}>
                {list.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {byBranch(branch.id)}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      </div>

      <h3>{t("Last 30 days by branch")}</h3>
      {!comparison ? (
        <Loading />
      ) : (
        <table className="branchTable">
          <thead>
            <tr>
              <th>{t("Branch")}</th>
              <th>{t("Technicians")}</th>
              <th>{t("Jobs created")}</th>
              <th>{t("Jobs completed")}</th>
              <th>{t("Open jobs")}</th>
              <th>{t("Hours clocked in")}</th>
              <th>{t("Average rating")}</th>
            </tr>
          </thead>
          <tbody>
            {comparison.map((row) => (
              <tr key={row.id}>
                <td>{row.name}</td>
                <td>{row.technicians}</td>
                <td>{row.jobs_created}</td>
                <td>{row.jobs_completed}</td>
                <td>{row.open_jobs}</td>
                <td>{row.hours_clocked}</td>
                <td>{row.rating == null ? "–" : t("{rating} ({count})", { rating: row.rating.toFixed(1), count: row.reviews })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
