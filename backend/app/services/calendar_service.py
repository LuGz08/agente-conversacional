"""
Servicio de integración con Google Calendar.

Autenticación: OAuth2 Authorization Code Flow.
  Las credenciales se gestionan mediante app.core.oauth2.
  Para autorizar por primera vez, visitar GET /auth/google desde el navegador.

  Este módulo expone únicamente las funciones:
    - create_visit_event()
    - delete_visit_event()

  Todo lo relacionado con autenticación está encapsulado en _build_service().
  Si el token no está disponible o expiró irrecuperablemente, las operaciones
  retornan None / False (sin lanzar excepción) para no interrumpir el flujo
  conversacional.

Variables de entorno relevantes (ver app/core/oauth2.py para el detalle):
  GOOGLE_OAUTH2_CLIENT_FILE  → credenciales del cliente OAuth2 (default: oauth2_client.json)
  GOOGLE_TOKEN_FILE          → token almacenado (default: token.json)
  GOOGLE_REDIRECT_URI        → URI de callback (default: http://localhost:8000/auth/google/callback)
  GOOGLE_CALENDAR_TIMEZONE   → zona horaria para los eventos (default: America/Santiago)
"""

import os
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

_DEFAULT_TIMEZONE = "America/Santiago"


def _build_service():
    """
    Construye el cliente de la API de Google Calendar usando OAuth2.
    Retorna None si el token no está disponible o no es válido.
    """
    from googleapiclient.discovery import build
    from app.core.oauth2 import get_credentials

    credentials = get_credentials()
    if credentials is None:
        logger.warning(
            "[GoogleCalendar] No hay credenciales OAuth2 válidas. "
            "Visita GET /auth/google para autorizar."
        )
        return None

    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def create_visit_event(
    technician_google_calendar_id: str,
    technician_name: str,
    client_name: str,
    client_address: str,
    service_name: str,
    starts_at: datetime,
    ends_at: datetime,
    observations: str | None = None,
) -> str | None:
    """
    Crea un evento en el Google Calendar del técnico para una visita agendada.

    Parámetros:
        technician_google_calendar_id  → ID del calendario del técnico (su email de Google)
        technician_name                → nombre del técnico (para logs)
        client_name                    → nombre del cliente (incluido en el título del evento)
        client_address                 → dirección del cliente (location del evento)
        service_name                   → nombre del servicio (incluido en el título)
        starts_at / ends_at            → datetimes con o sin tzinfo
        observations                   → descripción adicional opcional

    Retorna el ID del evento creado, o None si la operación falla o no está configurada.
    """
    service = _build_service()
    if service is None:
        return None

    timezone = os.environ.get("GOOGLE_CALENDAR_TIMEZONE", _DEFAULT_TIMEZONE)

    # Formatear datetimes para la API (RFC3339)
    def _fmt(dt: datetime) -> str:
        if dt.tzinfo is None:
            # Asumir zona local del servidor si no tiene tzinfo
            return dt.isoformat()
        return dt.isoformat()

    description_parts = [f"Servicio: {service_name}"]
    if observations:
        description_parts.append(f"Observaciones: {observations}")

    event_body = {
        "summary": f"Visita técnica – {service_name} ({client_name})",
        "location": client_address,
        "description": "\n".join(description_parts),
        "start": {
            "dateTime": _fmt(starts_at),
            "timeZone": timezone,
        },
        "end": {
            "dateTime": _fmt(ends_at),
            "timeZone": timezone,
        },
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "popup", "minutes": 30},
            ],
        },
    }

    try:
        created = (
            service.events()
            .insert(calendarId=technician_google_calendar_id, body=event_body)
            .execute()
        )
        event_id = created.get("id")
        logger.info(
            "[GoogleCalendar] Evento creado para '%s': event_id=%s",
            technician_name,
            event_id,
        )
        return event_id
    except Exception as exc:
        logger.error(
            "[GoogleCalendar] Error al crear evento para '%s': %s",
            technician_name,
            exc,
        )
        print(f"[GoogleCalendar] ERROR al crear evento para '{technician_name}': {exc}")
        import traceback
        traceback.print_exc()
        return None


def delete_visit_event(
    technician_google_calendar_id: str,
    event_id: str,
) -> bool:
    """
    Elimina un evento del calendario del técnico.
    Útil al cancelar una visita.

    Retorna True si se eliminó correctamente, False en caso de error.
    """
    service = _build_service()
    if service is None:
        return False

    try:
        service.events().delete(
            calendarId=technician_google_calendar_id,
            eventId=event_id,
        ).execute()
        logger.info(
            "[GoogleCalendar] Evento eliminado: calendar=%s event_id=%s",
            technician_google_calendar_id,
            event_id,
        )
        return True
    except Exception as exc:
        logger.error(
            "[GoogleCalendar] Error al eliminar evento %s: %s",
            event_id,
            exc,
        )
        return False
