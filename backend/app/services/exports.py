"""CSV, Excel and a printable monthly register (PDF)."""
from __future__ import annotations

import calendar
import csv
import io
from collections import defaultdict
from datetime import date

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .reports import Cell, fmt, summary

HEADER = ["Date", "ID", "Name", "Group", "Type", "Department", "Status", "Check-in", "Check-out", "Hours",
          "Source", "Camera", "Note"]
CODE = {"present": "P", "late": "L", "absent": "A", "excused": "E", "holiday": "H", "off": "-", "pending": "?"}
FILL = {"present": "E4F5EA", "late": "FDF1DC", "absent": "FBE6E7", "excused": "E8EEFE"}


def _rows(cells: list[Cell]) -> list[list]:
    out = []
    for c in sorted(cells, key=lambda c: (c.day, c.person.name)):
        r = c.row()
        out.append([c.day.isoformat(), r["employee_code"], r["name"], r["group"] or "", r["person_type"],
                    r["department"] or "", c.status, fmt(r["check_in"]), fmt(r["check_out"]),
                    r["hours"] if r["hours"] is not None else "", r["source"] or "", r["camera"] or "",
                    r["note"] or ""])
    return out


def to_csv(cells: list[Cell]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(_rows(cells))
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens UTF-8 names correctly


def to_xlsx(cells: list[Cell]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance"
    ws.append(HEADER)
    for row in _rows(cells):
        ws.append(row)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        color = FILL.get(row[6].value)
        if color:
            row[6].fill = PatternFill("solid", fgColor=color)
    for i, width in enumerate([11, 10, 24, 14, 9, 14, 9, 9, 9, 7, 8, 14, 30], start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"

    s = summary(cells)
    ws2 = wb.create_sheet("Summary")
    ws2.append(["Group", "Expected", "Present", "Late", "Absent", "Excused", "Rate"])
    for g in s["by_group"]:
        ws2.append([g["group"], g["expected"], g["present"], g["late"], g["absent"], g["excused"],
                    g["rate"] if g["rate"] is not None else ""])
    for cell in ws2[1]:
        cell.font = Font(bold=True)
    for row in ws2.iter_rows(min_row=2, min_col=7, max_col=7):
        row[0].number_format = "0.0%"
    ws2.column_dimensions["A"].width = 20

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def register_pdf(cells: list[Cell], year: int, month: int, title: str) -> bytes:
    """A classic attendance register: one row per person, one column per day of the month."""
    n_days = calendar.monthrange(year, month)[1]
    per: dict[int, dict[int, str]] = defaultdict(dict)
    people = {}
    for c in cells:
        people[c.person.id] = c.person
        per[c.person.id][c.day.day] = c.status

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=10)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, _latin(f"Attendance register: {title}, {calendar.month_name[month]} {year}"), new_x="LMARGIN",
             new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    pdf.cell(0, 5, "P present  L late  A absent  E excused  H holiday  - no school", new_x="LMARGIN", new_y="NEXT")

    name_w, day_w, tot_w = 48, (277 - 48 - 3 * 9) / n_days, 9
    pdf.set_font("Helvetica", "B", 7)
    pdf.cell(name_w, 6, "Name", border=1)
    for d in range(1, n_days + 1):
        weekend = date(year, month, d).weekday() >= 5
        pdf.set_fill_color(235, 235, 235)
        pdf.cell(day_w, 6, str(d), border=1, align="C", fill=weekend)
    for label in ("P", "A", "%"):
        pdf.cell(tot_w, 6, label, border=1, align="C")
    pdf.ln()

    pdf.set_font("Helvetica", "", 7)
    for pid, person in sorted(people.items(), key=lambda kv: kv[1].name):
        statuses = per[pid]
        pdf.cell(name_w, 5, _latin(person.name[:30]), border=1)
        present = absent = 0
        for d in range(1, n_days + 1):
            st = statuses.get(d, "")
            if st in ("present", "late"):
                present += 1
            elif st == "absent":
                absent += 1
            if st == "absent":
                pdf.set_text_color(190, 40, 40)
            pdf.cell(day_w, 5, CODE.get(st, ""), border=1, align="C")
            pdf.set_text_color(0, 0, 0)
        total = present + absent
        pdf.cell(tot_w, 5, str(present), border=1, align="C")
        pdf.cell(tot_w, 5, str(absent), border=1, align="C")
        pdf.cell(tot_w, 5, f"{round(100 * present / total)}" if total else "", border=1, align="C")
        pdf.ln()
    return bytes(pdf.output())


def _latin(text: str) -> str:
    # The core PDF fonts are Latin-1 only; replace anything else rather than fail.
    return text.encode("latin-1", "replace").decode("latin-1")
