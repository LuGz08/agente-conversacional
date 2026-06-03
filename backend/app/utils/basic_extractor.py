import re
from sqlalchemy.orm import Session

from app.core.models import Service, Zone
from app.utils.time_parser import parse_time_expression


def extract_basic_entities(message: str, db: Session | None = None) -> dict:
    text = message.strip()
    lowered = text.lower()

    result = {
        "user_name": None,
        "contact": None,
        "zone": None,
        "service_name": None,
        "address": None,
        "target_date": None,
        "window_start": None,
        "window_end": None,
    }

    # -------------------------
    # Nombre
    # -------------------------
    name_patterns = [
        r"me llamo\s+([A-Za-zÁÉÍÓÚáéíóúÑñ ]+)",
        r"soy\s+([A-Za-zÁÉÍÓÚáéíóúÑñ ]+)",
        r"mi nombre es\s+([A-Za-zÁÉÍÓÚáéíóúÑñ ]+)",
    ]

    for pattern in name_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            result["user_name"] = match.group(1).strip()
            break

    # -------------------------
    # Contacto / teléfono
    # -------------------------
    phone_match = re.search(r"(\+?\d[\d\s]{7,15})", text)
    if phone_match:
        result["contact"] = phone_match.group(1).strip()

    # -------------------------
    # Dirección básica
    # -------------------------
    # Los patrones usan un lookahead negativo para detenerse antes de palabras
    # clave de agendamiento ("en cuanto", "para el", "quiero", "horario", etc.)
    # o al primer punto/coma, evitando capturar texto de scheduling junto con la dirección.
    _SCHED_STOP = (
        r"(?=\s*[,.]|\s+(?:en cuanto|para el|quiero|horario|que sea|cualquier|"
        r"próxima|proxima|semana|lunes|martes|miércoles|miercoles|jueves|viernes|"
        r"sábado|sabado|domingo|mañana|tarde|noche|hoy|después|despues|$))"
    )
    address_patterns = [
        rf"(?:mi dirección es|mi direccion es|vivo en|la dirección es|la direccion es)\s+(.+?){_SCHED_STOP}",
        rf"((?:calle|av\.?|avenida|pasaje)\s+.+?){_SCHED_STOP}",
    ]

    for pattern in address_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            result["address"] = match.group(1).strip().rstrip(".,;")
            break

    # -------------------------
    # Zona desde BD
    # -------------------------
    if db is not None:
        zones = db.query(Zone).all()
        for zone in zones:
            if zone.name.lower() in lowered:
                result["zone"] = zone.name
                break

    # -------------------------
    # Servicio desde BD
    # -------------------------
    if db is not None:
        services = db.query(Service).all()

        # 1. Coincidencia exacta/contiene nombre completo
        for service in services:
            if service.name.lower() in lowered:
                result["service_name"] = service.name
                break

        # 2. Coincidencia parcial por palabras clave
        if not result["service_name"]:
            for service in services:
                service_words = [
                    word for word in service.name.lower().split()
                    if word not in {"de", "la", "el", "y"}
                ]

                # si varias palabras del servicio aparecen en el mensaje, lo damos por match
                matches = sum(1 for word in service_words if word in lowered)

                # caso especial: verbo de reparación + objeto específico
                repair_verbs = {"reparar", "arreglar", "mantener", "mantencion", "mantenimiento"}
                has_repair_verb = any(verb in lowered for verb in repair_verbs)

                if matches >= 2 or (matches >= 1 and len(service_words) == 1):
                    result["service_name"] = service.name
                    break

                if has_repair_verb and matches >= 1:
                    result["service_name"] = service.name
                    break

                # fallback más generoso para ocr frases como 'reparar mi lavadora'
                if "lavadora" in lowered and "lavadora" in service.name.lower():
                    result["service_name"] = service.name
                    break

    # -------------------------
    # Fecha y hora desde expresiones en texto
    # -------------------------
    parsed_time = parse_time_expression(text)

    if parsed_time.get("target_date"):
        result["target_date"] = parsed_time["target_date"]

    if parsed_time.get("window_start"):
        result["window_start"] = parsed_time["window_start"]

    if parsed_time.get("window_end"):
        result["window_end"] = parsed_time["window_end"]

    return result