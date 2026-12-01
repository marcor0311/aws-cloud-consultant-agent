"""Agent 6: the executive report as one PDF, built from the case's real records."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

WORK = colors.HexColor("#647d8c")
WAIT = colors.HexColor("#dccbb0")
INK = colors.HexColor("#2f3b45")


def duration(seconds):
    if seconds is None:
        return "sin registro"
    minutes = seconds / 60
    if minutes < 60:
        return f"{minutes:.0f} min" if minutes >= 1 else f"{seconds:.0f} s"
    hours = minutes / 60
    return f"{hours:.1f} h" if hours < 24 else f"{hours / 24:.1f} días"


def timing_chart(stages, width=174 * mm):
    """One bar per agent: process time (work) and the rest of its lead time (wait)."""
    label_w, value_w, row_h, bar_h = 58 * mm, 22 * mm, 11 * mm, 4.2 * mm
    bar_w = width - label_w - value_w
    longest = max((s["lead"] or 0 for s in stages), default=0) or 1
    height = row_h * len(stages) + 9 * mm
    drawing = Drawing(width, height)
    for index, stage in enumerate(stages):
        y = height - (index + 1) * row_h
        drawing.add(
            String(0, y + 2.2 * mm, stage["label"], fontSize=9.5, fillColor=INK)
        )
        if stage.get("mode"):
            drawing.add(
                String(
                    0, y - 1.4 * mm, stage["mode"], fontSize=7, fillColor=colors.grey
                )
            )
        lead, work = stage["lead"] or 0, min(stage["process"] or 0, stage["lead"] or 0)
        drawing.add(
            Rect(
                label_w,
                y,
                bar_w * work / longest,
                bar_h,
                fillColor=WORK,
                strokeColor=None,
            )
        )
        drawing.add(
            Rect(
                label_w + bar_w * work / longest,
                y,
                bar_w * (lead - work) / longest,
                bar_h,
                fillColor=WAIT,
                strokeColor=None,
            )
        )
        drawing.add(
            String(
                width,
                y + 1.2 * mm,
                duration(stage["lead"]),
                fontSize=9.5,
                fillColor=INK,
                textAnchor="end",
                fontName="Helvetica-Bold",
            )
        )
    work = sum(s["process"] or 0 for s in stages)
    wait = sum(max((s["lead"] or 0) - (s["process"] or 0), 0) for s in stages)
    drawing.add(Rect(0, 1 * mm, 3 * mm, 3 * mm, fillColor=WORK, strokeColor=None))
    drawing.add(
        String(
            4.5 * mm,
            1.3 * mm,
            f"Process time (trabajo): {duration(work)}",
            fontSize=8.5,
            fillColor=INK,
        )
    )
    drawing.add(Rect(62 * mm, 1 * mm, 3 * mm, 3 * mm, fillColor=WAIT, strokeColor=None))
    drawing.add(
        String(
            66.5 * mm,
            1.3 * mm,
            f"Espera: {duration(wait)}",
            fontSize=8.5,
            fillColor=INK,
        )
    )
    return drawing


def render(summary):
    """Only what the report is for: lead time and process time per agent."""
    styles = getSampleStyleSheet()
    out = BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Informe ejecutivo: {summary['project']}",
    )

    def text(value, style="BodyText"):
        return Paragraph(escape(str(value)), styles[style])

    timings = summary.get("timings") or []
    total = sum(t["lead"] or 0 for t in timings)
    story = [
        text(f"Informe ejecutivo: {summary['project']}", "Title"),
        text(summary.get("company", ""), "Heading3"),
        Spacer(1, 6 * mm),
        text(
            f"Tiempo transcurrido por agente (lead time total: {duration(total)})",
            "Heading2",
        ),
        timing_chart(timings),
        Spacer(1, 4 * mm),
        text(
            "Lead time: tiempo total desde que el agente recibe el expediente hasta que "
            "lo entrega a la siguiente etapa, incluidas las esperas."
        ),
        text(
            "Process time: tiempo en que el agente estuvo ejecutándose realmente sobre "
            "el expediente. Las aprobaciones y respuestas humanas no suman process "
            "time: quedan dentro del lead time como espera."
        ),
    ]
    doc.build(story)
    return out.getvalue()
