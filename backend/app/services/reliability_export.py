"""The reliability report as an Excel workbook and a PDF, in the reader's language."""
import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.services.insights_export import HEAD_FILL, InsightsPdf, clean_title, written
from app.i18n import _


def range_text(data):
    start, end = (date.fromisoformat(data["range"][key]) for key in ("start", "end"))
    return _("{start} to {end}", start=written(start), end=written(end))


def blank(value):
    return "" if value is None else value


def summary_rows(data):
    totals = data["totals"]
    return [
        (_("Equipment"), totals["machines"]),
        (_("Failures (times equipment went down)"), totals["failures"]),
        (_("Downtime (hours)"), totals["downtime_hours"]),
        (_("Mean time between failures (hours)"), blank(totals["mtbf_hours"])),
        (_("Mean time to repair (hours)"), blank(totals["mttr_hours"])),
        (_("Completed jobs with failure codes"), data["coded_jobs"]),
    ]


def equipment_headings():
    return [_("Equipment"), _("Type"), _("Customer"), _("Failures"), _("Downtime (hours)"), _("MTBF (hours)"), _("MTTR (hours)")]


def equipment_row(row):
    return [row["name"], row["equipment_type"] or "", row["customer"] or "", row["failures"], row["downtime_hours"], blank(row["mtbf_hours"]), blank(row["mttr_hours"])]


def type_headings():
    return [_("Equipment type"), _("Equipment"), _("Failures"), _("Downtime (hours)"), _("MTBF (hours)"), _("MTTR (hours)")]


def type_row(row):
    return [row["equipment_type"], row["machines"], row["failures"], row["downtime_hours"], blank(row["mtbf_hours"]), blank(row["mttr_hours"])]


def to_xlsx(data, company):
    book = Workbook()

    def sheet(title, headings, rows, first=False):
        page = book.active if first else book.create_sheet()
        page.title = clean_title(title)
        page.append(headings)
        for cell in page[1]:
            cell.font = Font(bold=True)
            cell.fill = HEAD_FILL
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        for row in rows:
            page.append(row)
            # Names people typed stay text: Excel never runs them as formulas.
            for cell in page[page.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"
        page.freeze_panes = "A2"
        for index in range(1, len(headings) + 1):
            page.column_dimensions[page.cell(1, index).column_letter].width = 22
        return page

    summary = sheet(_("Summary"), [_("Reliability for {company}", company=company.name), range_text(data)], summary_rows(data), first=True)
    summary.column_dimensions["A"].width = 44
    sheet(_("Equipment"), equipment_headings(), [equipment_row(row) for row in data["equipment"]])
    sheet(_("Equipment types"), type_headings(), [type_row(row) for row in data["by_type"]])
    sheet(_("Causes"), [_("Cause"), _("Jobs")], [[row["label"], row["count"]] for row in data["causes"]])
    sheet(_("Problems"), [_("Problem"), _("Jobs")], [[row["label"], row["count"]] for row in data["problems"]])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class ReliabilityPdf(InsightsPdf):
    def header(self):
        from app.services.report_pdf import INK, LINE, MUTED, clean

        self.set_font("Helvetica", "B", 13)
        self.set_text_color(*INK)
        self.cell(0, 7, clean(self.company_name), new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 9)
        self.set_text_color(*MUTED)
        self.cell(0, 5, clean(_("Reliability") + f"  -  {self.subtitle}"), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(*LINE)
        self.line(16, self.get_y() + 2, 194, self.get_y() + 2)
        self.ln(6)


def to_pdf(data, company):
    from app.services.report_pdf import INK, MUTED, clean
    from app.services.insights_export import shown

    pdf = ReliabilityPdf(company.name, range_text(data))
    pdf.add_page()
    pdf.section(_("Summary"))
    pdf.set_font("Helvetica", "", 10)
    for label, value in summary_rows(data):
        pdf.set_text_color(*MUTED)
        pdf.cell(110, 6, clean(label))
        pdf.set_text_color(*INK)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, shown(value), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)

    def table_or_none(title, headings, rows, widths, empty):
        pdf.section(title)
        if rows:
            pdf.table(headings, rows, widths)
        else:
            pdf.set_font("Helvetica", "", 10)
            pdf.cell(0, 6, clean(empty), new_x="LMARGIN", new_y="NEXT")

    none = _("No downtime recorded in this range.")
    table_or_none(_("Top failing equipment"), equipment_headings(), [equipment_row(row) for row in data["top_failing"]], [40, 26, 34, 18, 22, 19, 19], none)
    table_or_none(_("By equipment type"), type_headings(), [type_row(row) for row in data["by_type"]], [48, 24, 22, 28, 28, 28], none)
    no_codes = _("No completed jobs with failure codes in this range.")
    table_or_none(_("Most common causes"), [_("Cause"), _("Jobs")], [[row["label"], row["count"]] for row in data["causes"]], [140, 30], no_codes)
    table_or_none(_("Most common problems"), [_("Problem"), _("Jobs")], [[row["label"], row["count"]] for row in data["problems"]], [140, 30], no_codes)
    return bytes(pdf.output())
