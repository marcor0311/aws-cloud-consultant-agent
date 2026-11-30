"""Full offline acceptance journey; enable with make test-demo after both envs exist."""

import json
import os
import sqlite3
from datetime import datetime

import pytest

from app.demos.workflow import run_demo


@pytest.mark.skipif(os.getenv("RUN_MOCK_E2E") != "1", reason="run with make test-demo")
def test_livekit_booking_to_langgraph_collaboration_and_handoff(tmp_path):
    directory = tmp_path / "full-journey"
    report = run_demo(directory, collaborate=True)
    assert report["external_connections"] == []
    first, second = report["projects"]
    assert first["status"] == "ready_for_stage_2" and first["revision"] == 3
    assert second["status"] == "awaiting_review" and second["revision"] == 1
    assert len(report["slack_outbox"]) == 3
    for project in report["projects"]:
        call = json.loads(
            (directory / f"{project['project_id']}-call.json").read_text()
        )
        assert call["sdk"] == "livekit" and call["call_closed"] is True
        tools = [name for turn in call["trace"] for name in turn["tools"]]
        assert tools == [
            "preparar_confirmacion_cliente",
            "iniciar_verificacion_cliente",
            "validar_codigo_correo",
            "consultar_horarios",
            "agendar_reunion",
            "end_call",
        ]
        folder = (
            directory / "artifacts" / project["project_id"] / f"v{project['revision']}"
        )
        expected = {
            "meeting-transcript.md",
            "executive-summary.md",
            "presentation.md",
        }
        if project["status"] == "ready_for_stage_2":
            expected.add("speaker-notes.md")
        assert {p.name for p in folder.iterdir()} == expected
    metrics = report["metrics"][0]
    assert metrics["stage_1"]["completed_at"] is not None
    assert (
        metrics["stage_1"]["process_union_seconds"] < metrics["stage_1"]["lead_seconds"]
    )
    transfer = next(h for h in metrics["handoffs"] if h["to_phase"] == "stage-2")
    assert transfer["accepted_by"] == "executive-direction-agent"
    with sqlite3.connect(directory / "workflow.sqlite3") as db:
        receipts = [
            json.loads(row[0])
            for row in db.execute(
                "SELECT payload FROM workflow_records WHERE kind='call_receipt'"
            )
        ]
        assert len(receipts) == 2
        for project in report["projects"]:
            call = json.loads(
                (directory / f"{project['project_id']}-call.json").read_text()
            )
            receipt = next(r for r in receipts if r["case_id"] == project["case_id"])
            assert (
                datetime.fromisoformat(receipt["closed_at"]).timestamp()
                >= call["trace"][-1]["ended_at"]
            )
        assert db.execute("SELECT count(*) FROM workflow_projects").fetchone()[0] == 2
        assert (
            db.execute("SELECT count(*) FROM workflow_collaboration_notes").fetchone()[
                0
            ]
            == 2
        )
        assert (
            db.execute(
                "SELECT count(*) FROM workflow_handoffs WHERE accepted_at IS NOT NULL"
            ).fetchone()[0]
            >= 6
        )


@pytest.mark.skipif(os.getenv("RUN_MOCK_E2E") != "1", reason="run with make test-demo")
def test_dashboard_chat_meeting_and_architecture_handoff(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    from app.demos.dashboard import rehearsal
    from app.demos.workflow import local_server

    need = "Necesitamos registrar el inventario de las dos tiendas y alertar cuando se agote."
    case_dir = tmp_path / "dashboard"
    case_dir.mkdir()
    now = datetime.fromisoformat("2026-11-06T08:00:00-06:00").timestamp()
    with (
        rehearsal(case_dir, now=now) as app,
        local_server(app) as url,
        sync_playwright() as browser,
    ):
        chromium = browser.chromium.launch(executable_path=os.getenv("INSUMOS_BROWSER"))
        page = chromium.new_page()
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(url + "/")
                else route.abort()
            ),
        )
        page.goto(url)
        expect(
            page.get_by_role("heading", name="Mapa de colaboración", level=1)
        ).to_be_visible()
        stages = page.get_by_role("group", name="Etapas del proceso").get_by_role(
            "button"
        )
        expect(stages).to_have_count(6)
        expect(stages.nth(0)).to_have_attribute("aria-current", "step")
        expect(page.locator("#human-name")).to_have_text("Cliente")
        for i in range(6):
            stages.nth(i).click()
            page.get_by_role("button", name="Ver detalle").click()
            expect(page.locator("#walkthrough li").first).to_be_visible()
            page.get_by_role("button", name="Ocultar detalle").click()
        stages.nth(3).click()
        expect(page.locator("#detail-owner")).to_contain_text("FinOps Analyst")
        stages.nth(0).click()
        message = page.get_by_label("Mensaje")
        page.get_by_role("button", name="Responder").click()
        expect(message).to_be_focused()
        receive = page.get_by_role("log")
        send = page.get_by_role("button", name="Enviar")

        def turn(text, expected):
            message.fill(text)
            send.click()
            expect(receive).to_contain_text(expected, timeout=30000)

        def click(name, expected):
            page.get_by_role("button", name=name).click()
            expect(receive).to_contain_text(expected, timeout=30000)

        client_code = page.locator("#rehearsal-client-code").inner_text()
        turn(client_code, "¿Es correcto?")
        mail = page.locator("#rehearsal-mail")
        expect(mail).to_contain_text("Sin mensajes")
        click("Confirmar código", "Envié el código")
        expect(mail).to_contain_text("Código de verificación")
        code = mail.inner_text().split()[-1]
        assert code.isdigit() and len(code) == 6
        turn(code, "Correo verificado")
        turn("El lunes a las 10:15", "Solo se permiten horas en punto o y media")
        turn("lunes a las 2pm", "Disponible el 2026-11-09 a las 14:00")
        turn("lunes a las 10:30", "¿Las 10:30 de la mañana o de la noche?")
        turn(
            "Quiero una reunión el lunes a las 10:30 am",
            "Disponible el 2026-11-09 a las 10:30",
        )
        expect(mail).not_to_contain_text("Invitación de calendario")
        click("Confirmar cita", "Cita agendada")
        expect(mail).to_contain_text("Invitación de calendario")
        turn(need, "Preparé los insumos")
        expect(page.locator("#rehearsal-package")).to_contain_text(need)
        page.get_by_text("Vista previa de la presentación").click()
        expect(page.locator("#rehearsal-package")).to_contain_text(
            "Necesidades del cliente"
        )
        revised = "Preparar un sistema de inventario para las dos tiendas."
        turn(revised, "Guardé el ajuste")
        expect(page.locator("#rehearsal-package")).to_contain_text(revised)
        click("Aprobar presentación", "Preparé el guion")
        click("Aprobar guion y entregar", "Dirección recibió los insumos aprobados")
        expect(stages.nth(1)).to_have_attribute("aria-current", "step")
        expect(page.locator("#human-name")).to_have_text("Junta directiva")
        expect(page.locator(".connector").nth(0)).to_have_attribute(
            "data-transferred", "true"
        )
        bypass = page.request.post(
            url + "/rehearsal/chat", data={"text": "sí"}, headers={"Origin": url}
        )
        assert bypass.status == 409
        for i, member in enumerate(("Presidencia", "Finanzas", "Operaciones"), 1):
            click(f"{member}: votar Sí", f"Votos registrados: {i} de 4")
            assert page.request.get(url + "/rehearsal/state").json()["receipt"] is None
        click("Tecnología: votar Sí", "¿En qué posición")
        expect(page.locator("#rehearsal-vote-count")).to_have_text(
            "4 de 4 votos registrados"
        )
        turn("1", "¿Cuál es el presupuesto")
        turn("18000", "¿Qué usuario de GitHub")
        page.get_by_label("Arquitecto disponible").select_option("arquitecta-demo")
        click("Seleccionar arquitecto", "¿Confirmas que registre la aprobación")
        expect(
            page.get_by_role("heading", name="Apertura por confirmar")
        ).to_be_visible()
        expect(page.locator("#rehearsal-plan")).to_contain_text("arquitecta-demo")
        assert page.request.get(url + "/rehearsal/state").json()["receipt"] is None
        with page.expect_response(
            lambda response: response.url == url + "/rehearsal/chat"
        ) as completion:
            page.get_by_role("button", name="Confirmar apertura").click()
        assert completion.value.ok, completion.value.text()
        expect(receive).to_contain_text("El agente 2 entregó a Arquitectura")
        expect(stages.nth(2)).to_have_attribute("aria-current", "step")
        expect(page.locator("#human-task")).to_be_hidden()
        expect(page.locator(".connector").nth(1)).to_have_attribute(
            "data-transferred", "true"
        )
        result = page.request.get(url + "/rehearsal/state").json()
        receipt = result["receipt"]
        assert receipt["case_id"] == result["case_id"]
        assert receipt["is_fictitious"] is True
        assert receipt["architecture_issue"]["assignee"] == "arquitecta-demo"
        assert revised in receipt["work"]["context"]
        assert need in receipt["work"]["scope"]
        published = case_dir / "github-preview" / "repository" / "docs" / "01-discovery"
        assert {
            "resumen-reunion.pdf",
            "ficha-proyecto.pdf",
            "presentacion.html",
            "presentacion.pdf",
            "transcripcion.pdf",
            "speaker-notes.md",
        } <= {path.name for path in published.iterdir()}
        page.get_by_text("Ver contenido del issue").click()
        expect(page.locator("#rehearsal-issue")).to_contain_text(need)
        assert {"initial_meeting", "preparation", "stage-2", "architecture"} <= {
            step["to_phase"] for step in result["handoffs"]
        }
        page.reload()
        expect(page.get_by_text("Recibo de Arquitectura")).to_be_visible()
        expect(
            page.get_by_role("heading", name="Apertura por confirmar")
        ).to_be_hidden()
        stages.nth(5).click()
        expect(page.locator("#detail-owner")).to_contain_text("Agente 6")
        chromium.close()
