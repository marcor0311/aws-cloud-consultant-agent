"""Run Calendar Assistant's existing tools for one turn of the local rehearsal."""

import json
import os
import re
import sys


def run(request):
    if os.environ.get("CALENDAR_ASSISTANT_MODE") != "mock":
        raise RuntimeError(
            "La entrada del dashboard de prueba requiere Calendar simulado."
        )
    from src.tools import calendar_mcp as calendar

    access = calendar._access
    for key, value in request.get("access", {}).items():
        setattr(access, key, value)
    action = request["action"]
    try:
        if action == "start":
            result = calendar.iniciar_verificacion_cliente(request["client_code"])
        elif action == "verify":
            result = calendar.validar_codigo_correo(request["code"])
        elif action == "resend":
            result = calendar.reenviar_codigo_correo()
        elif action == "availability":
            match = re.search(
                r"(?P<day>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{4})?|"
                r"\d{1,2} de [a-záéíóú]+(?: de \d{4})?|(?:pasado )?mañana|hoy|"
                r"lunes|martes|miércoles|jueves|viernes|sábado|domingo)"
                r"\s+(?:que viene\s+)?(?:a las?\s+)?(?P<time>.+)",
                request["text"],
                re.IGNORECASE,
            )
            if not match:
                raise ValueError(
                    "Escribe el día y la hora, por ejemplo «el lunes a las 10:30»."
                )
            result = calendar.consultar_horarios(
                match["day"], match["time"].strip().rstrip("?!.,")
            )
        elif action == "book":
            result = calendar.agendar_reunion(
                inicio=request["slot"],
                nombre="Cliente de prueba",
                tema="Descubrimiento",
            )
        elif action == "close":
            access.close()
            result = {"estado": "closed"}
        else:
            raise ValueError("Turno de agenda desconocido.")
    except ValueError as error:
        result = {"error": str(error)}
    return {
        "result": result,
        "access": {
            key: getattr(access, key)
            for key in ("session_id", "client_code", "email", "challenge_id")
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
