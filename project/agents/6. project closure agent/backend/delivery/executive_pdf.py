"""Agent 6: the executive report as one PDF, built from the case's real records."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def render(summary):
    """summary: project, company, stages [(stage, result, link)], cost, resources."""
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
    text = lambda value, style="BodyText": Paragraph(escape(str(value)), styles[style])  # noqa: E731
    story = [
        text(f"Informe ejecutivo: {summary['project']}", "Title"),
        text(summary.get("company", ""), "Heading3"),
        Spacer(1, 6 * mm),
        text("Resumen", "Heading2"),
        text(
            f"Arquitectura AWS en {summary['region']} aprobada, costeada y "
            f"entregada como infraestructura como código. Costo mensual estimado: "
            f"USD {summary['monthly_cost']} frente a un presupuesto de "
            f"USD {summary['monthly_budget']} ({summary['budget_result']})."
        ),
        Spacer(1, 4 * mm),
        text("Etapas del proyecto", "Heading2"),
    ]
    rows = [["Etapa", "Resultado", "Evidencia"]] + [
        [
            Paragraph(escape(a), styles["BodyText"]),
            Paragraph(escape(b), styles["BodyText"]),
            Paragraph(escape(c), styles["BodyText"]),
        ]
        for a, b, c in summary["stages"]
    ]
    table = Table(rows, colWidths=[38 * mm, 52 * mm, 84 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#232f3e")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d2d2d7")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story += [table, Spacer(1, 4 * mm), text("Servicios AWS", "Heading2")]
    story += [text(f"• {item}") for item in summary["resources"]]
    if summary.get("pending"):
        story += [Spacer(1, 4 * mm), text("Pendientes", "Heading2")]
        story += [text(f"• {item}") for item in summary["pending"]]
    doc.build(story)
    return out.getvalue()
