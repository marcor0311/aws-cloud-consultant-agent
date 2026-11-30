"""Monthly cost from the AWS public rates published in the baseline catalog.

The catalog keeps AWS Price List rates per meter (examples/baseline-agent/
*rates.<region>.json, with SKU, tiers and source). FinOps multiplies the approved
architecture's monthly usage by those rates. AWS Pricing Calculator automation is
disabled while the Codex sandbox cannot launch a browser; meters without a catalog
rate are listed as pending, never priced by guess.
"""

import csv
import io
import json
from decimal import Decimal
from pathlib import Path

from app.core.config import BACKEND_DIR

BASELINES = BACKEND_DIR.parents[2] / "aws-cloud-consultant-baseline-modules"
RATES_DIR = BASELINES / "examples" / "baseline-agent"

# Architecture dimension → catalog meter, when the names differ.
METER_ALIASES = {
    "s3-egress": "internet-egress",
    "cdn-https-requests": "cloudfront-us-https",
    "cdn-viewer-egress": "cloudfront-us-egress",
    "workflow-log-ingestion": "logs-ingest",
    "workflow-log-storage": "logs-storage",
    "lambda-x86-compute": "lambda-x86-gb-seconds",
}


def load_rates(region):
    rates, quoted = {}, set()
    for path in sorted(RATES_DIR.glob(f"*rates.{region}.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        quoted.add(data.get("quoted_on", ""))
        for meter, rate in data["rates"].items():
            rates.setdefault(meter, rate)
    return rates, max(quoted, default="")


def _tiered(quantity, tiers):
    cost, remaining = Decimal(0), quantity
    for tier in tiers:
        start = Decimal(tier["start"])
        end = None if tier["end"] == "Inf" else Decimal(tier["end"])
        if quantity <= start:
            break
        span = (min(quantity, end) if end is not None else quantity) - start
        cost += span * Decimal(tier["price"])
        remaining -= span
    return cost


def _quantity(dimension, meter):
    quantity = Decimal(str(dimension["quantity"]))
    if meter == "lambda-x86-gb-seconds" and "millisecond" in dimension.get("unit", ""):
        memory = Decimal(str(dimension.get("memory_mb") or 128))
        return quantity / 1000 * memory / 1024
    return quantity


def estimate(package):
    """Lines, subtotal and budget comparison for an architecture package."""
    contract = package["economic_contract"]
    region = package["region"]
    rates, quoted_on = load_rates(region)
    lines, pending = [], []
    for pricing_input in contract["pricing_inputs"]:
        for dimension in pricing_input["dimensions"]:
            dimension_id = dimension["dimension_id"]
            meter = METER_ALIASES.get(dimension_id, dimension_id)
            rate = rates.get(meter)
            line = {
                "resource_id": pricing_input["resource_id"],
                "service": pricing_input["aws_service"],
                "dimension": dimension_id,
                "quantity": str(dimension.get("quantity")),
                "unit": dimension.get("unit", ""),
            }
            if rate is None or dimension.get("quantity") is None:
                pending.append(f"{pricing_input['resource_id']}:{dimension_id}")
                lines.append({**line, "meter": "", "sku": "", "monthly_usd": None})
                continue
            cost = _tiered(_quantity(dimension, meter), rate["tiers"])
            lines.append(
                {
                    **line,
                    "meter": meter,
                    "sku": rate.get("sku", ""),
                    "monthly_usd": str(cost.quantize(Decimal("0.01"))),
                }
            )
    subtotal = sum(
        (Decimal(item["monthly_usd"]) for item in lines if item["monthly_usd"]),
        Decimal(0),
    ).quantize(Decimal("0.01"))
    budget = contract.get("budget") or {}
    monthly_budget = (
        Decimal(str(budget["amount"]))
        if budget.get("status") == "known" and budget.get("period") == "month"
        else None
    )
    if monthly_budget is None:
        result = "unknown"
    elif subtotal > monthly_budget:
        result = "over_budget"
    elif subtotal > monthly_budget * Decimal("0.9"):
        result = "near_limit"
    else:
        result = "within_budget"
    resources = {item["resource_id"] for item in lines}
    pending_resources = sorted({item.split(":")[0] for item in pending})
    return {
        "region": region,
        "currency": "USD",
        "rates_quoted_on": quoted_on,
        "lines": lines,
        "monthly_subtotal": str(subtotal),
        "monthly_budget": str(monthly_budget) if monthly_budget is not None else None,
        "budget_result": result,
        "pending_meters": pending,
        "coverage_percent": round(
            100 * (len(resources) - len(pending_resources)) / max(len(resources), 1)
        ),
        "pending_resources": pending_resources,
    }


def documents(result, revision):
    """The FinOps deliverables: summary, line items (CSV and Excel) and raw data."""
    header = [
        "resource_id",
        "service",
        "dimension",
        "quantity",
        "unit",
        "meter",
        "sku",
        "monthly_usd",
    ]
    table = io.StringIO()
    writer = csv.writer(table)
    writer.writerow(header)
    for line in result["lines"]:
        writer.writerow([line[key] if line[key] is not None else "" for key in header])
    rows = "\n".join(
        f"| {line['resource_id']} | {line['dimension']} | {line['quantity']} "
        f"{line['unit']} | {line['monthly_usd'] or 'sin tarifa en el catálogo'} |"
        for line in result["lines"]
    )
    summary = (
        f"# Estimación de costos AWS (arquitectura v{revision:03d})\n\n"
        f"- Región: `{result['region']}`\n"
        f"- Fuente de precios: tarifas públicas de AWS Price List del catálogo de "
        f"baselines (cotizadas el {result['rates_quoted_on']})\n"
        f"- Subtotal mensual: USD {result['monthly_subtotal']}\n"
        f"- Presupuesto mensual: USD {result['monthly_budget'] or 'sin definir'}\n"
        f"- Resultado: {result['budget_result']}\n"
        f"- Cobertura: {result['coverage_percent']}% de los recursos\n\n"
        "| Recurso | Dimensión | Consumo mensual | USD/mes |\n"
        "| --- | --- | --- | --- |\n"
        f"{rows}\n"
    )
    files = {
        "cost-estimate.md": summary.encode(),
        "cost-lines.csv": table.getvalue().encode(),
        "cost-analysis.json": json.dumps(result, ensure_ascii=False, indent=2).encode(),
    }
    try:
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.title = "Costos"
        sheet.append(header)
        for line in result["lines"]:
            sheet.append(
                [
                    float(line[key])
                    if key == "monthly_usd" and line[key]
                    else line[key]
                    for key in header
                ]
            )
        sheet.append([])
        sheet.append(
            [
                "Subtotal mensual (USD)",
                "",
                "",
                "",
                "",
                "",
                "",
                float(result["monthly_subtotal"]),
            ]
        )
        output = io.BytesIO()
        book.save(output)
        files["cost-estimate.xlsx"] = output.getvalue()
    except ImportError:
        pass
    return files


def rates_source_path():
    return Path(RATES_DIR)
