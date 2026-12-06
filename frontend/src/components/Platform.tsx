import { useCallback, useEffect, useState, type FormEvent } from "react";
import { platformCompanies, platformOverview, reactivateCompany, setCompanyPlan, suspendCompany, type PlatformCompany, type PlatformOverview } from "../services/api";
import { errorMessage, formatBytes, formatMoney } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";
import { Loading } from "./States";
import "./Platform.css";

function Tile({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="platformTile">
      <small>{label}</small>
      <strong>{value}</strong>
      {note && <span className="muted">{note}</span>}
    </div>
  );
}

/** The platform's owners: every company at a glance, and suspending one (nothing is deleted). */
export default function Platform() {
  const [overview, setOverview] = useState<PlatformOverview | null>(null);
  const [companies, setCompanies] = useState<PlatformCompany[]>([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [asking, setAsking] = useState<PlatformCompany | null>(null);
  const [reason, setReason] = useState("");
  const [planning, setPlanning] = useState<PlatformCompany | null>(null);
  const [plan, setPlan] = useState({ plan: "", extra: "", days: "" });

  const load = useCallback(() => {
    Promise.all([platformOverview(), platformCompanies(page, q)])
      .then(([summary, list]) => {
        setOverview(summary.overview);
        setCompanies(list.companies);
        setPages(list.pages);
      })
      .catch((problem) => setError(errorMessage(problem)));
  }, [page, q]);
  useEffect(load, [load]);

  if (error) return <div className="error">{error}</div>;
  if (!overview) return <Loading />;
  const { companies: counts, users, money, usage, security_last_7_days: security } = overview;

  const suspend = async (event: FormEvent) => {
    event.preventDefault();
    if (!asking) return;
    try {
      await suspendCompany(asking.id, reason.trim());
      toast(t("Company suspended"));
      setAsking(null);
      setReason("");
      load();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const changePlan = async (event: FormEvent) => {
    event.preventDefault();
    if (!planning) return;
    try {
      await setCompanyPlan(planning.id, {
        ...(plan.plan ? { plan: plan.plan } : {}),
        ...(plan.extra !== "" ? { extra_mechanics: Number(plan.extra) } : {}),
        ...(plan.days !== "" ? { trial_days: Number(plan.days) } : {}),
      });
      toast(t("Plan updated"));
      setPlanning(null);
      setPlan({ plan: "", extra: "", days: "" });
      load();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const reactivate = async (company: PlatformCompany) => {
    try {
      await reactivateCompany(company.id);
      toast(t("Company active again"));
      load();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };

  return (
    <section className="platform" aria-label={t("Platform")}>
      <div className="platformTiles">
        <Tile label={t("Companies")} value={counts.total} note={t("{count} suspended, {demo} demo copies", { count: counts.suspended, demo: counts.demo })} />
        <Tile label={t("People")} value={users.boss + users.mechanic + users.customer} note={t("{bosses} managers, {technicians} technicians, {customers} customers", { bosses: users.boss, technicians: users.mechanic, customers: users.customer })} />
        <Tile label={t("Monthly plan income (list price)")} value={formatMoney(money.monthly_recurring_cents)} note={t("{count} plans set to end", { count: money.cancelling })} />
        <Tile label={t("Failed payments, 30 days")} value={money.failed_payments_30_days} />
        <Tile label={t("Storage used")} value={formatBytes(usage.storage_bytes)} />
        <Tile label={t("Texts sent this month")} value={usage.texts_this_month} />
        <Tile label={t("Active API keys")} value={usage.active_api_keys} />
        <Tile label={t("Last 7 days")} value={security.failed_sign_ins} note={t("failed sign-ins, {count} accounts locked", { count: security.accounts_locked })} />
      </div>
      <p className="muted">{t("Errors, hosting costs and database size aren't kept in the app: see Sentry and your hosting dashboard.")}</p>

      <h2>{t("Companies")}</h2>
      <Field label={t("Search by name")}>
        <input
          value={q}
          onChange={(event) => {
            setQ(event.target.value);
            setPage(1);
          }}
        />
      </Field>
      <ul className="ruleList platformList">
        {companies.map((company) => (
          <li key={company.id}>
            <div>
              <strong>{company.name}</strong>
              {company.demo && <small className="muted"> · {t("Demo copy")}</small>}
              <small>
                {company.plan ? `${company.plan} (${company.plan_state})` : t("None")} · {t("People")}: {company.users} · {t("Storage used")}: {formatBytes(company.storage_bytes)} ·{" "}
                {company.suspended ? `${t("Suspended")}: ${company.suspended_reason ?? ""}` : company.deletion_due ? t("Waiting to be deleted") : t("Active")}
              </small>
            </div>
            <button className="secondary" onClick={() => setPlanning(company)}>
              {t("Change plan")}
            </button>
            {company.suspended ? (
              <button className="secondary" onClick={() => reactivate(company)}>
                {t("Reactivate")}
              </button>
            ) : (
              <button className="listAction danger" onClick={() => setAsking(company)}>
                {t("Suspend")}
              </button>
            )}
          </li>
        ))}
      </ul>
      {pages > 1 && (
        <div className="platformPages">
          <button className="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {t("Previous")}
          </button>
          <span>{t("Page {page} of {pages}", { page, pages })}</span>
          <button className="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {t("Next")}
          </button>
        </div>
      )}
      {planning && (
        <form className="form platformAsk" onSubmit={changePlan}>
          <h3>{t("Change the plan of {name}", { name: planning.name })}</h3>
          <Field label={t("Plan")} optional>
            <select value={plan.plan} onChange={(event) => setPlan({ ...plan, plan: event.target.value })}>
              <option value="">{t("Keep as it is")}</option>
              <option value="starter">{t("Starter")}</option>
              <option value="professional">{t("Professional")}</option>
              <option value="business">{t("Business")}</option>
            </select>
          </Field>
          <Field label={t("Extra technicians")} optional>
            <input value={plan.extra} onChange={(event) => setPlan({ ...plan, extra: event.target.value })} inputMode="numeric" />
          </Field>
          <Field label={t("Add trial days")} optional hint={t("A company with a paid plan can't be given trial days.")}>
            <input value={plan.days} onChange={(event) => setPlan({ ...plan, days: event.target.value })} inputMode="numeric" />
          </Field>
          <div className="docActions">
            <button className="primary-sm">{t("Save")}</button>
            <button type="button" className="secondary" onClick={() => setPlanning(null)}>
              {t("Cancel")}
            </button>
          </div>
        </form>
      )}
      {asking && (
        <form className="form platformAsk" onSubmit={suspend}>
          <h3>{t("Suspend {name}?", { name: asking.name })}</h3>
          <p className="muted">{t("Nobody in the company can sign in or use the API until you reactivate it. Nothing is deleted.")}</p>
          <Field label={t("Reason")}>
            <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={300} required />
          </Field>
          <div className="docActions">
            <button className="primary-sm" disabled={!reason.trim()}>
              {t("Suspend")}
            </button>
            <button type="button" className="secondary" onClick={() => setAsking(null)}>
              {t("Cancel")}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
