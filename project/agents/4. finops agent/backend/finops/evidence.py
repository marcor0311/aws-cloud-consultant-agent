"""Verified evidence imported from real AWS Pricing Calculator exports."""

import hashlib
import json
from base64 import b64decode
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from app.finops.calculator import CalculatorPreparation
from app.finops.models import FinOpsModel


class EvidenceArtifact(FinOpsModel):
    artifact_type: Literal["export_json", "export_csv", "export_pdf", "screenshot"]
    path: str = Field(min_length=1, max_length=500)
    media_type: str = Field(min_length=1, max_length=100)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class VerifiedCalculatorParameter(FinOpsModel):
    dimension_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")
    calculator_parameter: str = Field(min_length=1, max_length=100)
    planned_quantity: Decimal = Field(ge=0, max_digits=24, decimal_places=6)
    unit: str = Field(min_length=1, max_length=100)
    attributes: dict[str, str] = Field(default_factory=dict, max_length=20)
    verified_display: str = Field(min_length=1, max_length=500)


class PricingCalculatorEvidence(FinOpsModel):
    contract_version: Literal["1.0"] = "1.0"
    execution_id: str = Field(pattern=r"^pricing-[0-9a-f]{64}$")
    case_id: str = Field(min_length=1, max_length=120)
    project_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,59}$")
    architecture_revision: int = Field(ge=1)
    architecture_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    resource_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")
    service_type: str = Field(pattern=r"^[a-z][a-z0-9_]{1,79}$")
    aws_service: str = Field(min_length=1, max_length=120)
    region: str = Field(pattern=r"^[a-z]{2}(?:-[a-z]+)+-[0-9]$")
    parameters: list[VerifiedCalculatorParameter] = Field(min_length=1, max_length=50)
    monthly_cost: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=6
    )
    currency: Literal["USD"] | None = None
    executed_at: datetime
    estimate_url: str | None = Field(
        default=None,
        pattern=r"^https://calculator\.aws/#/estimate\?id=[0-9a-f]+$",
    )
    artifacts: list[EvidenceArtifact] = Field(default_factory=list, max_length=20)
    unrepresentable_parameters: list[str] = Field(default_factory=list, max_length=50)
    status: Literal["verified", "partial", "unverified"]
    provenance: Literal["aws_pricing_calculator"] = "aws_pricing_calculator"
    automation: Literal["codex_iab_playwright"] = "codex_iab_playwright"

    @model_validator(mode="after")
    def verification_is_evidence_backed(self):
        if self.executed_at.tzinfo is None or self.executed_at.utcoffset() is None:
            raise ValueError("executed_at debe incluir zona horaria.")
        if self.status == "verified":
            if self.monthly_cost is None or self.currency is None:
                raise ValueError("Una ejecución verificada requiere costo y moneda.")
            if not self.estimate_url or not self.artifacts:
                raise ValueError("Una ejecución verificada requiere URL y artefactos.")
            if self.unrepresentable_parameters:
                raise ValueError("Una ejecución verificada no puede omitir parámetros.")
        if self.status != "verified" and not self.unrepresentable_parameters:
            raise ValueError("La evidencia incompleta debe explicar sus limitaciones.")
        expected = self.make_execution_id(
            self.architecture_sha256,
            self.resource_id,
            self.region,
            self.parameters,
        )
        if self.execution_id != expected:
            raise ValueError("execution_id no corresponde a la entrada verificada.")
        return self

    @staticmethod
    def make_execution_id(architecture_sha256, resource_id, region, parameters):
        canonical = json.dumps(
            {
                "architecture_sha256": architecture_sha256,
                "resource_id": resource_id,
                "region": region,
                "parameters": [
                    item.model_dump(mode="json")
                    if isinstance(item, VerifiedCalculatorParameter)
                    else item
                    for item in parameters
                ],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return "pricing-" + hashlib.sha256(canonical.encode()).hexdigest()


class S3ExportEvidenceBuilder:
    """Validate the observed S3 export and fail loudly when its shape changes."""

    REGION_NAMES = {"us-east-1": "US East (N. Virginia)"}

    def build(
        self,
        preparation_payload,
        resource_id,
        export_payload,
        artifact,
        executed_at,
    ):
        preparation = CalculatorPreparation.model_validate(preparation_payload)
        artifact = EvidenceArtifact.model_validate(artifact)
        resource = next(
            (item for item in preparation.resources if item.resource_id == resource_id),
            None,
        )
        if resource is None or resource.service_type != "s3":
            raise ValueError("La preparación no contiene el recurso S3 solicitado.")
        if resource.status != "ready":
            raise ValueError("Solo una preparación S3 lista puede verificarse.")
        expected_region = self.REGION_NAMES.get(resource.region)
        if not expected_region:
            raise ValueError("La región todavía no fue validada contra la interfaz.")

        metadata = export_payload.get("Metadata", {})
        total = export_payload.get("Total Cost", {})
        services = export_payload.get("Groups", {}).get("Services", [])
        if metadata.get("Currency") != "USD" or "monthly" not in total:
            raise ValueError("Cambió la estructura monetaria de la exportación AWS.")
        if not services or any(
            item.get("Region") != expected_region for item in services
        ):
            raise ValueError("La exportación AWS no conserva la región esperada.")

        properties = {
            key: value
            for service in services
            for key, value in service.get("Properties", {}).items()
        }
        verified = []
        missing = []
        for dimension in resource.dimensions:
            label, display = self._expected_property(dimension)
            actual = properties.get(label)
            if actual != display:
                missing.append(
                    f"ui_mismatch:{dimension.dimension_id}:{label}:"
                    f"expected={display}:actual={actual}"
                )
                continue
            verified.append(
                VerifiedCalculatorParameter(
                    dimension_id=dimension.dimension_id,
                    calculator_parameter=dimension.calculator_parameter,
                    planned_quantity=dimension.quantity,
                    unit=dimension.unit,
                    attributes=dimension.attributes,
                    verified_display=actual,
                )
            )
        status = "verified" if not missing else "partial"
        execution_id = PricingCalculatorEvidence.make_execution_id(
            preparation.architecture_sha256,
            resource.resource_id,
            resource.region,
            verified,
        )
        return PricingCalculatorEvidence(
            execution_id=execution_id,
            case_id=preparation.case_id,
            project_id=preparation.project_id,
            architecture_revision=preparation.architecture_revision,
            architecture_sha256=preparation.architecture_sha256,
            resource_id=resource.resource_id,
            service_type="s3",
            aws_service="Amazon S3",
            region=resource.region,
            parameters=verified,
            monthly_cost=Decimal(total["monthly"]),
            currency="USD",
            executed_at=executed_at,
            estimate_url=metadata.get("Share Url"),
            artifacts=[artifact],
            unrepresentable_parameters=missing,
            status=status,
        )

    @staticmethod
    def _expected_property(dimension):
        quantity = format(dimension.quantity, "f")
        if (
            dimension.calculator_parameter == "monthly_storage"
            and dimension.attributes.get("storage_class") == "STANDARD"
        ):
            return "S3 Standard storage", f"{quantity} GB per month"
        if dimension.calculator_parameter == "monthly_requests":
            operation = dimension.attributes.get("operation")
            if operation == "GET":
                return (
                    "GET, SELECT, and all other requests from S3 Standard",
                    quantity,
                )
        if dimension.calculator_parameter == "monthly_data_transfer_out":
            if dimension.attributes.get("destination") == "internet":
                return "DT Outbound: Internet", f"{quantity} GB per month"
        raise ValueError(
            f"La dimensión {dimension.dimension_id} no tiene mapeo UI validado."
        )


class CalculatorExportField(FinOpsModel):
    dimension_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")
    service_row: int = Field(ge=0, lt=50)
    service_name: str = Field(min_length=1, max_length=120)
    property_name: str = Field(min_length=1, max_length=150)
    display_template: str = Field(min_length=1, max_length=150)
    per_dimension_id: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{1,62}$"
    )

    @model_validator(mode="after")
    def template_contains_quantity(self):
        if self.display_template.count("{quantity}") != 1:
            raise ValueError("display_template requiere exactamente un {quantity}.")
        return self


class CalculatorExport(FinOpsModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    resource_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")
    export_json: str = Field(min_length=1, max_length=1_000_000)
    backup_format: Literal["csv", "pdf"]
    backup_base64: str = Field(min_length=1, max_length=8_000_000)
    region_display: str = Field(min_length=1, max_length=120)
    executed_at: datetime
    fields: list[CalculatorExportField] = Field(min_length=1, max_length=50)

    def build_evidence(self, preparation):
        resource = next(
            (
                item
                for item in preparation.resources
                if item.resource_id == self.resource_id
            ),
            None,
        )
        if resource is None or resource.status != "ready":
            raise ValueError("El recurso debe estar listo para cotizar.")
        try:
            export = json.loads(self.export_json)
            metadata = export["Metadata"]
            rows = export["Groups"]["Services"]
            total = Decimal(str(export["Total Cost"]["monthly"]))
            row_total = sum(
                Decimal(str(row["Service Cost"]["monthly"])) for row in rows
            )
        except (KeyError, TypeError, ValueError, ArithmeticError) as error:
            raise ValueError(
                "Exportación de AWS Pricing Calculator inválida."
            ) from error
        if (
            not isinstance(metadata, dict)
            or metadata.get("Currency") != "USD"
            or not rows
        ):
            raise ValueError("La exportación debe incluir servicios y costos en USD.")
        if (
            not total.is_finite()
            or not row_total.is_finite()
            or abs(total - row_total) > Decimal("0.01")
        ):
            raise ValueError("El total mensual de AWS no reconcilia con sus filas.")
        expected_region = S3ExportEvidenceBuilder.REGION_NAMES.get(
            resource.region, self.region_display
        )
        if self.region_display != expected_region or any(
            row.get("Region") != expected_region for row in rows
        ):
            raise ValueError("Las filas del cálculo no coinciden con la región.")
        dimensions = {item.dimension_id: item for item in resource.dimensions}
        fields = {item.dimension_id: item for item in self.fields}
        column_refs = {(item.service_row, item.property_name) for item in self.fields}
        if (
            fields.keys() != dimensions.keys()
            or len(fields) != len(self.fields)
            or len(column_refs) != len(self.fields)
            or {item.service_row for item in self.fields} != set(range(len(rows)))
        ):
            raise ValueError(
                "El mapeo debe cubrir todas las dimensiones y filas una vez."
            )
        parameters = []
        for dimension_id, dim in dimensions.items():
            field = fields[dimension_id]
            row = rows[field.service_row]
            properties = row.get("Properties")
            observed = (
                properties.get(field.property_name)
                if isinstance(properties, dict)
                else None
            )
            quantity = dim.quantity
            if field.per_dimension_id is not None:
                divisor = dimensions.get(field.per_dimension_id)
                if (
                    resource.service_type != "lambda"
                    or dim.metric != "compute_duration"
                    or not divisor
                    or divisor.metric != "invocations"
                    or not divisor.quantity
                ):
                    raise ValueError(
                        "La duración media requiere invocaciones de Lambda mayores a cero."
                    )
                quantity /= divisor.quantity
            quantity = format(quantity.normalize(), "f")
            expected = field.display_template.replace("{quantity}", quantity)
            if (
                row.get("Service Name") != field.service_name
                or str(observed) != expected
            ):
                raise ValueError(f"El cálculo AWS no coincide con {dimension_id}.")
            parameters.append(
                VerifiedCalculatorParameter(
                    dimension_id=dimension_id,
                    calculator_parameter=dim.calculator_parameter,
                    planned_quantity=dim.quantity,
                    unit=dim.unit,
                    attributes=dim.attributes,
                    verified_display=expected,
                )
            )
        backup = b64decode(self.backup_base64, validate=True)
        if self.backup_format == "pdf":
            if not backup.startswith(b"%PDF-"):
                raise ValueError("El respaldo PDF no tiene una cabecera PDF válida.")
        else:
            csv_text = backup.decode("utf-8-sig")
            if "," not in csv_text or "\x00" in csv_text or "\n" not in csv_text:
                raise ValueError("El respaldo CSV no es un CSV de texto válido.")
        bundle = {
            "estimate.json": (
                "export_json",
                "application/json",
                self.export_json.encode("utf-8"),
            ),
            f"estimate.{self.backup_format}": (
                f"export_{self.backup_format}",
                "application/pdf" if self.backup_format == "pdf" else "text/csv",
                backup,
            ),
        }
        evidence = PricingCalculatorEvidence(
            execution_id=PricingCalculatorEvidence.make_execution_id(
                preparation.architecture_sha256,
                resource.resource_id,
                resource.region,
                parameters,
            ),
            case_id=preparation.case_id,
            project_id=preparation.project_id,
            architecture_revision=preparation.architecture_revision,
            architecture_sha256=preparation.architecture_sha256,
            resource_id=resource.resource_id,
            service_type=resource.service_type,
            aws_service=resource.aws_service,
            region=resource.region,
            parameters=parameters,
            monthly_cost=total,
            currency="USD",
            executed_at=self.executed_at,
            estimate_url=metadata.get("Share Url"),
            artifacts=[
                EvidenceArtifact(
                    artifact_type=kind,
                    path=f"estimates/{resource.resource_id}/{name}",
                    media_type=media,
                    sha256=hashlib.sha256(raw).hexdigest(),
                )
                for name, (kind, media, raw) in bundle.items()
            ],
            status="verified",
        )
        return evidence, {
            f"estimates/{resource.resource_id}/{name}": raw
            for name, (_, _, raw) in bundle.items()
        }
