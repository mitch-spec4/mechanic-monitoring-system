import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Users } from "lucide-react";
import { customerContacts, invite, setContactPermissions, type Contact } from "../services/api";
import { errorMessage } from "../lib/format";
import { t } from "../i18n";
import { toast } from "./Feedback";
import Field from "./Field";

const ABILITIES = [
  ["billing", "See and pay quotes and invoices"],
  ["approve", "Approve or reject quotes"],
  ["request", "Ask for service"],
] as const;

/** The people who can sign in for a customer, what each may do, and inviting another. */
export default function CustomerContacts({ customerId }: { customerId: number }) {
  const [contacts, setContacts] = useState<Contact[] | null>(null);
  const [form, setForm] = useState({ name: "", email: "" });
  const load = useCallback(() => {
    customerContacts(customerId).then((data) => setContacts(data.contacts)).catch((problem) => toast(errorMessage(problem), "error"));
  }, [customerId]);
  useEffect(load, [load]);
  const toggle = async (contact: Contact, key: keyof Contact["permissions"]) => {
    try {
      const answer = await setContactPermissions(contact.id, { [key]: !contact.permissions[key] });
      setContacts((list) => (list ?? []).map((item) => (item.id === contact.id ? answer.contact : item)));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const send = async (event: FormEvent) => {
    event.preventDefault();
    try {
      const sent = await invite({ name: form.name, email: form.email, role: "customer", customer_id: customerId });
      toast(sent.emailed ? t("Invitation emailed") : t("Invitation made: the code is {code}", { code: sent.code }));
      setForm({ name: "", email: "" });
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  return (
    <section className="jobCard wide">
      <div className="jobCardHead">
        <h2>
          <Users size={16} /> {t("People with access")}
        </h2>
        <span className="jobBadge">{contacts?.length ?? 0}</span>
      </div>
      <ul className="ruleList">
        {(contacts ?? []).map((contact) => (
          <li key={contact.id}>
            <div>
              <strong>{contact.name}</strong> <small>{contact.email}</small>
            </div>
            <fieldset className="mentionPicker">
              <legend className="visuallyHidden">{t("What {name} may do", { name: contact.name })}</legend>
              {ABILITIES.map(([key, label]) => (
                <label key={key} className="checkRow">
                  <input type="checkbox" checked={contact.permissions[key]} onChange={() => toggle(contact, key)} /> {t(label)}
                </label>
              ))}
            </fieldset>
          </li>
        ))}
      </ul>
      <form className="form" onSubmit={send}>
        <Field label={t("Name")}>
          <input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} maxLength={150} required />
        </Field>
        <Field label={t("Email")}>
          <input type="email" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} required />
        </Field>
        <button className="secondary">{t("Invite another person")}</button>
      </form>
    </section>
  );
}
