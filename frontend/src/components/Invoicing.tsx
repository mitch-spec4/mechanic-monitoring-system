import { useCallback, useEffect, useState, type FormEvent } from "react";
import { FilePlus, FileText, Receipt, Settings as SettingsIcon } from "lucide-react";
import {
  createInvoice, createQuote, customers, decideQuote, deleteInvoice, deleteQuote, invoiceFromQuote, invoicesList, invoicingSettings, issueInvoice, mpesaSettings, mpesaStatus, openPdf, payWithMpesa, quotesList,
  recordPayment, reversePayment, saveInvoicingSettings, saveMpesaSettings, sendQuote, voidInvoice, type DocInput, type MpesaSettings, type User,
} from "../services/api";
import type { CustomerSummary, DocLineInput, Invoice, InvoicingSettings, Quote } from "../services/types";
import { errorMessage, formatDate, formatDay, formatMoney } from "../lib/format";
import { mark, t } from "../i18n";
import { confirmAction, toast } from "./Feedback";
import Field from "./Field";
import { EmptyState, Loading } from "./States";
import "./Invoicing.css";

const METHODS = [mark("Cash"), mark("Bank transfer"), mark("M-Pesa"), mark("Card"), mark("Other")];
const TONES: Record<string, string> = { Paid: "done", Approved: "done", Overdue: "urgent", "Partly paid": "progress", Unpaid: "pending", Sent: "assigned", Draft: "cancel", Void: "cancel", Rejected: "urgent", Expired: "cancel", Issued: "assigned" };
const STATUS_NAMES: Record<string, string> = { Paid: mark("Paid"), Approved: mark("Approved"), Overdue: mark("Overdue"), "Partly paid": mark("Partly paid"), Unpaid: mark("Unpaid"), Sent: mark("Sent"), Draft: mark("Draft"), Void: mark("Void"), Rejected: mark("Rejected"), Expired: mark("Expired"), Issued: mark("Issued") };

function Pill({ status }: { status: string }) {
  return (
    <span className="status" style={{ ["--st" as string]: `var(--st-${TONES[status] ?? "cancel"})` }}>
      {t(STATUS_NAMES[status] ?? status)}
    </span>
  );
}

type Open = { kind: "quote" | "invoice"; id: number } | { kind: "new"; of: "quote" | "invoice" } | null;

export default function Invoicing({ user }: { user: User }) {
  const boss = user.role === "boss";
  const [tab, setTab] = useState<"invoices" | "quotes" | "settings">("invoices");
  const [quotes, setQuotes] = useState<Quote[] | null>(null);
  const [invoices, setInvoices] = useState<Invoice[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<Open>(null);

  const reload = useCallback(() => {
    Promise.all([quotesList(), invoicesList()])
      .then(([q, i]) => {
        setQuotes(q.quotes);
        setInvoices(i.invoices);
      })
      .catch((problem) => setError(errorMessage(problem)));
  }, []);
  useEffect(reload, [reload]);

  // What an action answers with is the document as it now is: show that at once rather than wait for the lists to be fetched again.
  const changed = (result?: unknown) => {
    const answer = (result ?? {}) as { invoice?: Invoice; quote?: Quote };
    const put = <T extends { id: number }>(list: T[] | null, next: T) => (list ? (list.some((item) => item.id === next.id) ? list.map((item) => (item.id === next.id ? next : item)) : [next, ...list]) : list);
    if (answer.invoice) setInvoices((list) => put(list, answer.invoice as Invoice));
    if (answer.quote) setQuotes((list) => put(list, answer.quote as Quote));
    if (!answer.invoice && !answer.quote) reload();
    else if (answer.invoice && !answer.quote) window.setTimeout(reload, 1500);
  };
  if (error) return <div className="error">{error}</div>;
  if (!quotes || !invoices) return <Loading />;
  const done = () => {
    setOpen(null);
    reload();
  };
  const owed = invoices.filter((invoice) => invoice.status === "Issued").reduce((sum, invoice) => sum + invoice.balance_cents, 0);

  if (open?.kind === "new") return <DocForm of={open.of} onDone={done} onCancel={() => setOpen(null)} />;
  if (open) {
    const doc = open.kind === "quote" ? quotes.find((quote) => quote.id === open.id) : invoices.find((invoice) => invoice.id === open.id);
    if (doc) return open.kind === "quote" ? <QuoteView quote={doc as Quote} boss={boss} user={user} onBack={() => setOpen(null)} onChanged={changed} onOpenInvoice={(id) => setOpen({ kind: "invoice", id })} /> : <InvoiceView invoice={doc as Invoice} boss={boss} onBack={() => setOpen(null)} onChanged={changed} />;
  }

  return (
    <section className="invoicing" aria-label={t("Quotes and invoices")}>
      <div className="invoicingBar" role="tablist">
        {(["invoices", "quotes"] as const).map((name) => (
          <button key={name} role="tab" aria-selected={tab === name} className={tab === name ? "active" : ""} onClick={() => setTab(name)}>
            {name === "invoices" ? t("Invoices") : t("Quotes")}
          </button>
        ))}
        {boss && (
          <button role="tab" aria-selected={tab === "settings"} className={tab === "settings" ? "active" : ""} onClick={() => setTab("settings")}>
            <SettingsIcon size={14} /> {t("Tax and terms")}
          </button>
        )}
      </div>
      {tab === "settings" && boss ? (
        <SettingsForm />
      ) : (
        <>
          <div className="invoicingHead">
            <p className="muted">{tab === "invoices" ? t("Still owed: {amount}", { amount: formatMoney(owed) }) : t("Quotes you send are answered by the customer here.")}</p>
            {boss && (
              <button className="primary-sm" onClick={() => setOpen({ kind: "new", of: tab === "invoices" ? "invoice" : "quote" })}>
                <FilePlus size={14} /> {tab === "invoices" ? t("New invoice") : t("New quote")}
              </button>
            )}
          </div>
          {(tab === "invoices" ? invoices : quotes).length === 0 ? (
            <EmptyState icon={<Receipt size={26} />} title={tab === "invoices" ? t("No invoices yet") : t("No quotes yet")} text={boss ? t("Make one for a customer and it shows here.") : t("When your service company sends one, it shows here.")} />
          ) : (
            <ul className="ruleList docList">
              {tab === "invoices"
                ? invoices.map((invoice) => (
                    <li key={invoice.id}>
                      <button className="docRow" onClick={() => setOpen({ kind: "invoice", id: invoice.id })}>
                        <strong>{invoice.number ?? t("Draft")}</strong>
                        <span>{invoice.customer_name}</span>
                        <Pill status={invoice.payment_status} />
                        <span className="docMoney">{formatMoney(invoice.total_cents)}</span>
                      </button>
                    </li>
                  ))
                : quotes.map((quote) => (
                    <li key={quote.id}>
                      <button className="docRow" onClick={() => setOpen({ kind: "quote", id: quote.id })}>
                        <strong>{quote.number}</strong>
                        <span>{quote.customer_name}</span>
                        <Pill status={quote.display_status} />
                        <span className="docMoney">{formatMoney(quote.total_cents)}</span>
                      </button>
                    </li>
                  ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

function Lines({ doc }: { doc: Quote | Invoice }) {
  return (
    <table className="docLines">
      <thead>
        <tr>
          <th>{t("Description")}</th>
          <th>{t("Qty")}</th>
          <th>{t("Price")}</th>
          <th>{t("Total")}</th>
        </tr>
      </thead>
      <tbody>
        {doc.lines.map((line, index) => (
          <tr key={index}>
            <td>{line.description}</td>
            <td>{line.quantity}</td>
            <td>{formatMoney(line.unit_cents)}</td>
            <td>{formatMoney(line.total_cents)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <th colSpan={3}>{t("Subtotal")}</th>
          <td>{formatMoney(doc.subtotal_cents)}</td>
        </tr>
        {doc.discount_cents > 0 && (
          <tr>
            <th colSpan={3}>{t("Discount")}</th>
            <td>−{formatMoney(doc.discount_cents)}</td>
          </tr>
        )}
        {doc.tax_cents > 0 && (
          <tr>
            <th colSpan={3}>
              {doc.tax_label} ({doc.tax_percent}%)
            </th>
            <td>{formatMoney(doc.tax_cents)}</td>
          </tr>
        )}
        <tr className="docTotal">
          <th colSpan={3}>{t("Total")}</th>
          <td>{formatMoney(doc.total_cents)}</td>
        </tr>
      </tfoot>
    </table>
  );
}

function PdfButton({ path, label }: { path: string; label: string }) {
  return (
    <button className="secondary" onClick={() => openPdf(path).catch((problem) => toast(errorMessage(problem), "error"))}>
      <FileText size={14} /> {label}
    </button>
  );
}

function useAct(onChanged: (result?: unknown) => void) {
  const [busy, setBusy] = useState(false);
  return {
    busy,
    run: async (action: () => Promise<unknown>, message?: string) => {
      if (busy) return false;
      setBusy(true);
      try {
        const result = await action();
        if (message) toast(message);
        onChanged(result);
        return true;
      } catch (problem) {
        toast(errorMessage(problem), "error");
        return false;
      } finally {
        setBusy(false);
      }
    },
  };
}

function QuoteView({ quote, boss, user, onBack, onChanged, onOpenInvoice }: { quote: Quote; boss: boolean; user: User; onBack: () => void; onChanged: (result?: unknown) => void; onOpenInvoice: (id: number) => void }) {
  const { busy, run } = useAct(onChanged);
  const [name, setName] = useState(boss ? "" : user.name);
  const [note, setNote] = useState("");
  const answerable = quote.display_status === "Sent";
  const answer = (decision: "approve" | "reject") => (event: FormEvent) => {
    event.preventDefault();
    run(() => decideQuote(quote.id, decision, name, note), decision === "approve" ? t("Quote approved") : t("Quote rejected"));
  };
  return (
    <section className="docView">
      <button className="listAction" onClick={onBack}>
        {t("Back")}
      </button>
      <h2>
        {t("Quote")} {quote.number} <Pill status={quote.display_status} />
      </h2>
      <p className="muted">
        {quote.customer_name}
        {quote.valid_until && ` · ${t("Valid until")} ${formatDate(quote.valid_until)}`}
      </p>
      <Lines doc={quote} />
      {quote.terms && <p className="docTerms">{quote.terms}</p>}
      {quote.decided_at && (
        <p className="muted">
          {quote.status === "Approved" ? t("Approved") : t("Rejected")} {t("by {name}", { name: quote.decided_by ?? "" })} · {formatDay(quote.decided_at)}
          {quote.decision_note && ` · ${quote.decision_note}`}
        </p>
      )}
      <div className="docActions">
        <PdfButton path={`/invoicing/quotes/${quote.id}/pdf`} label={t("PDF")} />
        {boss && quote.status === "Draft" && (
          <>
            <button className="primary-sm" disabled={busy} onClick={() => run(() => sendQuote(quote.id), t("Quote sent"))}>
              {t("Send to customer")}
            </button>
            <button
              className="listAction danger"
              disabled={busy}
              onClick={async () => {
                if (await confirmAction({ title: t("Delete {name}?", { name: quote.number }), message: t("A draft can be deleted."), confirmLabel: t("Delete"), cancelLabel: t("Keep it"), danger: true })) {
                  if (await run(() => deleteQuote(quote.id))) onBack();
                }
              }}
            >
              {t("Delete")}
            </button>
          </>
        )}
        {boss && quote.status === "Approved" && (quote.invoice_id ? (
          <button className="secondary" onClick={() => onOpenInvoice(quote.invoice_id as number)}>{t("Open the invoice")}</button>
        ) : (
          <button className="primary-sm" disabled={busy} onClick={() => run(async () => { const made = await invoiceFromQuote(quote.id); onOpenInvoice(made.invoice.id); }, t("Invoice made"))}>
            {t("Make an invoice")}
          </button>
        ))}
      </div>
      {answerable && (
        <form className="form docAnswer" onSubmit={answer("approve")}>
          <h3>{boss ? t("Record the customer's answer") : t("Your answer")}</h3>
          <Field label={boss ? t("Customer's name") : t("Your name")}>
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required />
          </Field>
          <Field label={t("Note")} optional>
            <input value={note} onChange={(event) => setNote(event.target.value)} maxLength={300} />
          </Field>
          <div className="docActions">
            <button className="primary-sm" disabled={busy || !name.trim()}>
              {t("Approve")}
            </button>
            <button type="button" className="listAction danger" disabled={busy || !name.trim()} onClick={answer("reject")}>
              {t("Reject")}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

function InvoiceView({ invoice, boss, onBack, onChanged }: { invoice: Invoice; boss: boolean; onBack: () => void; onChanged: (result?: unknown) => void }) {
  const { busy, run } = useAct(onChanged);
  const [paying, setPaying] = useState({ amount: "", method: "M-Pesa", reference: "", paid_on: new Date().toISOString().slice(0, 10), note: "" });
  const pay = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      const done = await recordPayment(invoice.id, paying);
      setPaying({ ...paying, amount: "", reference: "", note: "" });
      return done;
    }, t("Payment recorded"));
  };
  // Voiding and reversing both need a reason, asked for here rather than in a browser pop-up.
  const [asking, setAsking] = useState<{ title: string; go: (reason: string) => Promise<unknown>; done: string } | null>(null);
  const [reason, setReason] = useState("");
  const submitReason = async (event: FormEvent) => {
    event.preventDefault();
    if (asking && (await run(() => asking.go(reason.trim()), asking.done))) {
      setAsking(null);
      setReason("");
    }
  };
  return (
    <section className="docView">
      <button className="listAction" onClick={onBack}>
        {t("Back")}
      </button>
      <h2>
        {t("Invoice")} {invoice.number ?? t("Draft")} <Pill status={invoice.payment_status} />
      </h2>
      <p className="muted">
        {invoice.customer_name}
        {invoice.due_on && ` · ${t("Due")} ${formatDate(invoice.due_on)}`}
      </p>
      <Lines doc={invoice} />
      {invoice.status === "Issued" && (
        <p className="docBalance">
          {t("Paid")}: {formatMoney(invoice.paid_cents)} · <strong>{t("Balance due")}: {formatMoney(invoice.balance_cents)}</strong>
        </p>
      )}
      {invoice.payment_instructions && (
        <>
          <h3>{t("How to pay")}</h3>
          <p className="docTerms">{invoice.payment_instructions}</p>
        </>
      )}
      {invoice.terms && <p className="docTerms">{invoice.terms}</p>}
      {invoice.void_reason && <p className="muted">{t("Voided: {reason}", { reason: invoice.void_reason })}</p>}
      <div className="docActions">
        {invoice.number && <PdfButton path={`/invoicing/invoices/${invoice.id}/pdf`} label={t("PDF")} />}
        {boss && invoice.status === "Draft" && (
          <>
            <button className="primary-sm" disabled={busy} onClick={() => run(() => issueInvoice(invoice.id), t("Invoice issued"))}>
              {t("Issue invoice")}
            </button>
            <button
              className="listAction danger"
              disabled={busy}
              onClick={async () => {
                if (await confirmAction({ title: t("Delete this draft?"), message: t("A draft can be deleted."), confirmLabel: t("Delete"), cancelLabel: t("Keep it"), danger: true })) {
                  if (await run(() => deleteInvoice(invoice.id))) onBack();
                }
              }}
            >
              {t("Delete")}
            </button>
          </>
        )}
        {boss && invoice.status === "Issued" && invoice.paid_cents === 0 && (
          <button
            className="listAction danger"
            disabled={busy}
            onClick={() => setAsking({ title: t("Void {name}?", { name: invoice.number ?? "" }), go: (why) => voidInvoice(invoice.id, why), done: t("Invoice voided") })}
          >
            {t("Void")}
          </button>
        )}
      </div>
      {asking && (
        <form className="form docAnswer" onSubmit={submitReason}>
          <h3>{asking.title}</h3>
          <Field label={t("Why?")}>
            <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={300} required />
          </Field>
          <div className="docActions">
            <button className="primary-sm" disabled={busy || !reason.trim()}>
              {t("Confirm")}
            </button>
            <button type="button" className="secondary" onClick={() => setAsking(null)}>
              {t("Cancel")}
            </button>
          </div>
        </form>
      )}
      {invoice.payments.length > 0 && (
        <>
          <h3>{t("Payments")}</h3>
          <ul className="ruleList">
            {invoice.payments.map((payment) => (
              <li key={payment.id}>
                <div>
                  <strong>
                    {payment.kind === "reversal" ? "−" : ""}
                    {formatMoney(payment.amount_cents)}
                  </strong>{" "}
                  <small>
                    {t(payment.method)} · {formatDate(payment.paid_on)}
                    {payment.reference && ` · ${payment.reference}`}
                    {payment.kind === "reversal" && ` · ${t("Reversal")}${payment.note ? `: ${payment.note}` : ""}`}
                    {payment.reversed && ` · ${t("Reversed")}`}
                  </small>
                </div>
                {payment.kind === "payment" && <PdfButton path={`/invoicing/payments/${payment.id}/receipt`} label={t("Receipt")} />}
                {boss && payment.kind === "payment" && !payment.reversed && (
                  <button
                    className="listAction danger"
                    disabled={busy}
                    onClick={() => setAsking({ title: t("Reverse this payment?"), go: (why) => reversePayment(payment.id, why), done: t("Payment reversed") })}
                  >
                    {t("Reverse")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {invoice.mpesa && invoice.balance_cents > 0 && <MpesaPay invoice={invoice} onPaid={onChanged} />}
      {boss && invoice.status === "Issued" && invoice.balance_cents > 0 && (
        <form className="form docAnswer" onSubmit={pay} noValidate>
          <h3>{t("Record a payment")}</h3>
          <p className="muted">{t("This records money you already received. Nothing is charged here.")}</p>
          <Field label={t("Amount")}>
            <input value={paying.amount} onChange={(event) => setPaying({ ...paying, amount: event.target.value })} inputMode="decimal" required />
          </Field>
          <Field label={t("Method")}>
            <select value={paying.method} onChange={(event) => setPaying({ ...paying, method: event.target.value })}>
              {METHODS.map((method) => (
                <option key={method} value={method}>
                  {t(method)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("Reference")} optional hint={t("The M-Pesa code or bank slip number. It can only be used once on an invoice.")}>
            <input value={paying.reference} onChange={(event) => setPaying({ ...paying, reference: event.target.value })} maxLength={80} />
          </Field>
          <Field label={t("Date received")}>
            <input type="date" value={paying.paid_on} onChange={(event) => setPaying({ ...paying, paid_on: event.target.value })} />
          </Field>
          <button className="primary-sm" disabled={busy || !paying.amount.trim()}>
            {t("Record payment")}
          </button>
        </form>
      )}
    </section>
  );
}

const emptyLine = (): DocLineInput => ({ description: "", quantity: "1", unit_price: "" });

function DocForm({ of, onDone, onCancel }: { of: "quote" | "invoice"; onDone: () => void; onCancel: () => void }) {
  const [people, setPeople] = useState<CustomerSummary[]>([]);
  const [customer, setCustomer] = useState("");
  const [lines, setLines] = useState<DocLineInput[]>([emptyLine()]);
  const [discount, setDiscount] = useState("");
  const [date, setDate] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    customers().then((data) => setPeople(data.customers)).catch((problem) => toast(errorMessage(problem), "error"));
  }, []);
  const change = (index: number, patchLine: Partial<DocLineInput>) => setLines(lines.map((line, i) => (i === index ? { ...line, ...patchLine } : line)));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    try {
      const body: DocInput = { customer_id: Number(customer), lines, discount };
      if (of === "quote") await createQuote({ ...body, valid_until: date });
      else await createInvoice({ ...body, due_on: date });
      toast(of === "quote" ? t("Quote saved as a draft") : t("Invoice saved as a draft"));
      onDone();
    } catch (problem) {
      toast(errorMessage(problem), "error");
    } finally {
      setSaving(false);
    }
  };
  return (
    <form className="form docForm" onSubmit={submit}>
      <h2>{of === "quote" ? t("New quote") : t("New invoice")}</h2>
      <Field label={t("Customer")}>
        <select value={customer} onChange={(event) => setCustomer(event.target.value)} required>
          <option value="">{t("Choose a customer")}</option>
          {people.map((person) => (
            <option key={person.id} value={person.id}>
              {person.name}
            </option>
          ))}
        </select>
      </Field>
      <fieldset className="docLinesEditor">
        <legend>{t("Items")}</legend>
        {lines.map((line, index) => (
          <div className="docLineRow" key={index}>
            <Field label={t("Description")}>
              <input value={line.description} onChange={(event) => change(index, { description: event.target.value })} maxLength={200} required />
            </Field>
            <Field label={t("Qty")}>
              <input value={line.quantity} onChange={(event) => change(index, { quantity: event.target.value })} inputMode="decimal" required />
            </Field>
            <Field label={t("Price")}>
              <input value={line.unit_price} onChange={(event) => change(index, { unit_price: event.target.value })} inputMode="decimal" required />
            </Field>
            {lines.length > 1 && (
              <button type="button" className="listAction danger" onClick={() => setLines(lines.filter((_, i) => i !== index))}>
                {t("Remove line")}
              </button>
            )}
          </div>
        ))}
        <button type="button" className="secondary" onClick={() => setLines([...lines, emptyLine()])}>
          {t("Add a line")}
        </button>
      </fieldset>
      <Field label={t("Discount")} optional>
        <input value={discount} onChange={(event) => setDiscount(event.target.value)} inputMode="decimal" />
      </Field>
      <Field label={of === "quote" ? t("Valid until") : t("Due date")} optional>
        <input type="date" value={date} onChange={(event) => setDate(event.target.value)} />
      </Field>
      <div className="docActions">
        <button className="primary-sm" disabled={saving}>
          {t("Save draft")}
        </button>
        <button type="button" className="secondary" onClick={onCancel}>
          {t("Cancel")}
        </button>
      </div>
    </form>
  );
}

function SettingsForm() {
  const [settings, setSettings] = useState<InvoicingSettings | null>(null);
  const [rate, setRate] = useState("");
  useEffect(() => {
    invoicingSettings().then((data) => {
      setSettings(data.settings);
      setRate(String(data.settings.tax_percent));
    });
  }, []);
  if (!settings) return <Loading />;
  const save = async (event: FormEvent) => {
    event.preventDefault();
    try {
      const data = await saveInvoicingSettings({ tax_percent: Number(rate), tax_label: settings.tax_label, terms: settings.terms ?? "", payment_instructions: settings.payment_instructions ?? "" });
      setSettings(data.settings);
      toast(t("Saved"));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  return (
    <form className="form docForm" onSubmit={save}>
      <p className="muted">{t("New quotes and invoices copy these. Ones you already made keep the rate they were made with. Ask your accountant which tax applies; none is added until you set a rate.")}</p>
      <Field label={t("Tax name")}>
        <input value={settings.tax_label} onChange={(event) => setSettings({ ...settings, tax_label: event.target.value })} maxLength={20} required />
      </Field>
      <Field label={t("Tax rate (%)")}>
        <input value={rate} onChange={(event) => setRate(event.target.value)} inputMode="decimal" required />
      </Field>
      <Field label={t("Terms on quotes and invoices")} optional>
        <textarea value={settings.terms ?? ""} onChange={(event) => setSettings({ ...settings, terms: event.target.value })} maxLength={2000} rows={3} />
      </Field>
      <Field label={t("How customers pay you")} optional hint={t("Your paybill or till number, bank details… shown on invoices.")}>
        <textarea value={settings.payment_instructions ?? ""} onChange={(event) => setSettings({ ...settings, payment_instructions: event.target.value })} maxLength={1000} rows={3} />
      </Field>
      <button className="primary-sm">{t("Save")}</button>
      <MpesaForm />
    </form>
  );
}

/** "Pay with M-Pesa": a prompt goes to the phone; this watches for the answer for a couple of minutes. */
function MpesaPay({ invoice, onPaid }: { invoice: Invoice; onPaid: () => void }) {
  const [phone, setPhone] = useState("");
  const [amount, setAmount] = useState(String(Math.floor(invoice.balance_cents / 100)));
  const [state, setState] = useState<"idle" | "sending" | "waiting" | "failed">("idle");
  const [note, setNote] = useState("");
  const send = async (event: FormEvent) => {
    event.preventDefault();
    setState("sending");
    setNote("");
    try {
      const started = await payWithMpesa(invoice.id, phone, Number(amount));
      setState("waiting");
      for (let tries = 0; tries < 40; tries++) {
        await new Promise((resolve) => window.setTimeout(resolve, 3000));
        const { request } = await mpesaStatus(started.request.id);
        if (request.status === "paid") {
          toast(t("Payment received"));
          setState("idle");
          onPaid();
          return;
        }
        if (request.status !== "pending") {
          setState("failed");
          setNote(request.message || t("The payment wasn't completed."));
          return;
        }
      }
      setNote(t("Still waiting. If you entered your PIN, this invoice updates by itself when M-Pesa confirms."));
      setState("idle");
    } catch (problem) {
      setState("failed");
      setNote(errorMessage(problem));
    }
  };
  return (
    <form className="form docAnswer" onSubmit={send}>
      <h3>{t("Pay with M-Pesa")}</h3>
      <Field label={t("M-Pesa phone number")}>
        <input value={phone} onChange={(event) => setPhone(event.target.value)} inputMode="tel" placeholder="0712 345 678" required />
      </Field>
      <Field label={t("Amount to pay now")}>
        <input value={amount} onChange={(event) => setAmount(event.target.value)} inputMode="numeric" required />
      </Field>
      <button className="primary-sm" disabled={state === "sending" || state === "waiting" || !phone.trim() || !amount.trim()}>
        {t("Send M-Pesa prompt")}
      </button>
      <p role="status" className="muted">
        {state === "waiting" ? t("Check your phone and enter your M-Pesa PIN.") : note}
      </p>
    </form>
  );
}

/** The company's own M-Pesa (Safaricom Daraja) details. Off until switched on; secrets are never shown again. */
function MpesaForm() {
  const [settings, setSettings] = useState<MpesaSettings | null>(null);
  const [secrets, setSecrets] = useState({ consumer_key: "", consumer_secret: "", passkey: "" });
  useEffect(() => {
    mpesaSettings().then((data) => setSettings(data.settings)).catch(() => {});
  }, []);
  if (!settings) return null;
  const save = async () => {
    try {
      const data = await saveMpesaSettings({ ...settings, ...secrets });
      setSettings(data.settings);
      setSecrets({ consumer_key: "", consumer_secret: "", passkey: "" });
      toast(t("Saved"));
    } catch (problem) {
      toast(errorMessage(problem), "error");
    }
  };
  const kept = (set: boolean) => (set ? t("Saved. Type a new one to replace it.") : "");
  return (
    <fieldset className="docLinesEditor">
      <legend>{t("M-Pesa")}</legend>
      <p className="muted">
        {t("Lets customers pay your invoices from their phone, straight into your own paybill or till. Use the sandbox with Safaricom's test details first. Safaricom's callback address is")} <code>{settings.callback_base}…</code>
      </p>
      <Field label={t("Environment")}>
        <select value={settings.environment} onChange={(event) => setSettings({ ...settings, environment: event.target.value as MpesaSettings["environment"] })}>
          <option value="sandbox">{t("Sandbox (testing)")}</option>
          <option value="production" disabled={!settings.production_allowed}>
            {t("Live")}
          </option>
        </select>
      </Field>
      <Field label={t("Type")}>
        <select value={settings.till_type} onChange={(event) => setSettings({ ...settings, till_type: event.target.value as MpesaSettings["till_type"] })}>
          <option value="paybill">{t("Paybill")}</option>
          <option value="till">{t("Till (buy goods)")}</option>
        </select>
      </Field>
      <Field label={t("Shortcode")}>
        <input value={settings.shortcode ?? ""} onChange={(event) => setSettings({ ...settings, shortcode: event.target.value })} inputMode="numeric" maxLength={10} />
      </Field>
      <Field label={t("Consumer key")} hint={kept(settings.has_consumer_key)}>
        <input type="password" autoComplete="off" value={secrets.consumer_key} onChange={(event) => setSecrets({ ...secrets, consumer_key: event.target.value })} />
      </Field>
      <Field label={t("Consumer secret")} hint={kept(settings.has_consumer_secret)}>
        <input type="password" autoComplete="off" value={secrets.consumer_secret} onChange={(event) => setSecrets({ ...secrets, consumer_secret: event.target.value })} />
      </Field>
      <Field label={t("Passkey")} hint={kept(settings.has_passkey)}>
        <input type="password" autoComplete="off" value={secrets.passkey} onChange={(event) => setSecrets({ ...secrets, passkey: event.target.value })} />
      </Field>
      <label className="checkRow">
        <input type="checkbox" checked={settings.enabled} onChange={(event) => setSettings({ ...settings, enabled: event.target.checked })} /> {t("Let customers pay with M-Pesa")}
      </label>
      <button type="button" className="secondary" onClick={save}>
        {t("Save M-Pesa settings")}
      </button>
    </fieldset>
  );
}
