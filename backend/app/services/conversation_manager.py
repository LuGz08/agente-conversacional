from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.services.conversation_state import ConversationState, UserAction
from app.core.models import AgendaEvent, Client, Service, Visit, Zone
from app.services.scheduler import technician_has_conflict


# ---------------------------------------------------------------------------
# Helpers de normalización e inferencia de lenguaje natural
# ---------------------------------------------------------------------------

import unicodedata as _ud


def _normalize(text: str) -> str:
    """Minúsculas, sin tildes, sin espacios múltiples."""
    text = text.strip().lower()
    text = _ud.normalize("NFKD", text)
    text = "".join(ch for ch in text if not _ud.combining(ch))
    return " ".join(text.split())


_AFFIRMATIVE_TOKENS = {
    "si", "sí", "claro", "dale", "ok", "oka", "oki",
    "bueno", "perfecto", "listo", "por supuesto", "obvio",
    "confirmo", "confirmar", "afirmativo", "exacto", "correcto",
    "dámelo", "damelo", "muestramelo", "muéstramelo",
    "quiero", "me gustaria", "me gustaría",
}

_NEGATIVE_TOKENS = {
    "no", "nope", "nel", "negativo", "tampoco", "para nada",
    "no confirmo", "cancelar", "mejor no", "otra opcion",
    "otra opción", "quiero otra",
}


def _is_affirmative(text: str) -> bool:
    t = _normalize(text)
    return any(token in t for token in _AFFIRMATIVE_TOKENS)


def _is_negative(text: str) -> bool:
    t = _normalize(text)
    return any(token in t for token in _NEGATIVE_TOKENS)


_ORDINAL_MAP: dict[str, int] = {
    "primera": 0, "primero": 0, "primer": 0, "1": 0, "uno": 0,
    "segunda": 1, "segundo": 1, "2": 1, "dos": 1,
    "tercera": 2, "tercero": 2, "3": 2, "tres": 2,
    "cuarta": 3, "cuarto": 3, "4": 3, "cuatro": 3,
    "quinta": 4, "quinto": 4, "5": 4, "cinco": 4,
}


def _parse_selected_option(text: str, options: list) -> int | None:
    """Devuelve el índice 0-based de la opción mencionada, o None."""
    t = _normalize(text)
    for token, idx in _ORDINAL_MAP.items():
        if token in t.split() or token in t:
            if idx < len(options):
                return idx
    return None


class ConversationManager:
    """
    Administra la lógica conversacional base del MVP.

    En esta primera versión:
    - prioriza el flujo de agendamiento
    - completa el estado con datos extraídos
    - detecta qué falta
    - decide cuál es la siguiente pregunta
    - deja el estado listo para consultar disponibilidad
    """

    def get_or_create_state(
        self,
        session_id: str,
        existing_state: ConversationState | None = None,
    ) -> ConversationState:
        if existing_state is not None:
            return existing_state
        return ConversationState(session_id=session_id)

    def attach_slot_options(
        self,
        state: ConversationState,
        options: list[dict],
    ) -> ConversationState:
        state.set_offered_options(options)

        if options:
            state.step = "showing_options"
        else:
            state.step = "collect_availability"

        return state

    def build_options_message(self, state: ConversationState) -> str:
        if not state.offered_options:
            return (
                "No encontré horarios con las condiciones actuales. "
                "¿Quieres que probemos con otra fecha o una ventana horaria más amplia?"
            )

        # Formatear las opciones de slots para mostrarlas al usuario en un formato amigable.
        DAYS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
        MONTHS_ES = [
            "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
        ]

        def _fmt_slot(starts: str, ends: str) -> str:
            s = datetime.fromisoformat(starts)
            e = datetime.fromisoformat(ends)
            day_name = DAYS_ES[s.weekday()]
            month_name = MONTHS_ES[s.month]
            return (
                f"{day_name} {s.day} de {month_name} "
                f"{s.strftime('%H:%M')} a {e.strftime('%H:%M')} horas"
            )

        lines = ["Encontré estas opciones disponibles:\n"]
        for index, option in enumerate(state.offered_options, start=1):
            slot_str = _fmt_slot(option.starts_at, option.ends_at)
            lines.append(f"{index}. {option.technician_name} - {slot_str}\n")

        lines.append("¿Cuál prefieres?")
        return "\n".join(lines)

    @staticmethod
    def _format_friendly_datetime(dt_value) -> str:
        """Convierte un datetime o string ISO a formato legible en español."""
        DAYS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
        MONTHS_ES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio",
                     "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
        if isinstance(dt_value, str):
            dt_value = datetime.fromisoformat(dt_value)
        day_name = DAYS_ES[dt_value.weekday()]
        return f"{day_name} {dt_value.day} de {MONTHS_ES[dt_value.month]} de {dt_value.year}, {dt_value.strftime('%H:%M')}"

    @staticmethod
    def _format_friendly_time(dt_value) -> str:
        """Extrae solo la hora en formato HH:MM."""
        if isinstance(dt_value, str):
            dt_value = datetime.fromisoformat(dt_value)
        return dt_value.strftime("%H:%M")

    def build_confirmation_summary(self, state: ConversationState) -> str:
        if state.selected_option_index is None:
            return "Todavía no tengo una opción seleccionada."

        selected = state.offered_options[state.selected_option_index]

        product_str = ""
        if state.identified_product:
            p = state.identified_product
            product_str = f"{p.get('tipo', '')} {p.get('marca', '')} {p.get('modelo', '')}".strip()

        return (
            "Perfecto. Este sería el resumen de la reserva:\n"
            f"- Nombre: {state.client_name or '(no registrado)'}\n"
            f"- Contacto: {state.client_contact or '(no registrado)'}\n"
            f"- Producto: {product_str or state.service_name or '(no identificado)'}\n"
            f"- Problema: {state.problem_description or '(no especificado)'}\n"
            f"- Zona: {state.zone}\n"
            f"- Dirección: {state.address}\n"
            f"- Fecha: {self._format_friendly_datetime(selected.starts_at).split(',')[0].title()} ({state.target_date})\n"
            f"- Horario: {self._format_friendly_time(selected.starts_at)} a {self._format_friendly_time(selected.ends_at)}\n"
            f"- Técnico: {selected.technician_name}\n"
            "¿Confirmas esta opción?"
        )


    # -----------------------------------------------------------------------
    # Inferencia de acto conversacional con contexto de estado
    # -----------------------------------------------------------------------

    def infer_user_action(
        self,
        state: ConversationState,
        user_message: str,
    ) -> UserAction:
        """
        Infiere lo que el usuario está pidiendo considerando el paso actual y
        el último mensaje del agente, no solo el texto del mensaje.

        Esto resuelve casos como:
          - "confirmo" / "no" cuando se espera confirmación de reserva
          - "la segunda" cuando hay opciones presentadas
        """
        text = _normalize(user_message)

        # --- Confirmación / rechazo de reserva ---
        if state.step == "awaiting_slot_confirmation":
            if _is_negative(text):
                return UserAction(action="reject_booking", confidence=0.95)
            if _is_affirmative(text):
                return UserAction(action="confirm_booking", confidence=0.95)

        # --- Selección de opción cuando hay opciones presentadas ---
        if state.offered_options:
            idx = _parse_selected_option(text, state.offered_options)
            if idx is not None:
                return UserAction(
                    action="select_option",
                    confidence=0.9,
                    payload={"index": idx},
                )

        # --- Reagendar / cancelar ---
        if any(w in text for w in ["reagendar", "reprogramar", "cambiar hora", "cambiar visita"]):
            return UserAction(action="ask_reschedule", confidence=0.85)
        if any(w in text for w in ["cancelar", "anular", "eliminar visita"]):
            return UserAction(action="ask_cancel", confidence=0.85)

        return UserAction(action="unknown", confidence=0.2)

    def resolve_service_id(self, db: Session, service_name: str) -> int:
        service = (
            db.query(Service)
            .filter(Service.name.ilike(service_name))
            .first()
        )

        if not service:
            raise HTTPException(status_code=404, detail="Servicio no encontrado")

        return service.id

    def resolve_zone_id(self, db: Session, zone_name: str) -> int:
        if not zone_name:
            raise HTTPException(status_code=400, detail="La zona es requerida")

        zone = (
            db.query(Zone)
            .filter(Zone.name.ilike(zone_name))
            .first()
        )

        if zone:
            return zone.id

        zone = Zone(name=zone_name)
        db.add(zone)
        db.commit()
        db.refresh(zone)
        return zone.id
    
    
    
    
    def get_or_create_client(
        self,
        db: Session,
        *,
        name: str,
        contact: str,
        address: str,
        zone_id: int,
    ) -> Client:
        client = db.query(Client).filter(Client.contact == contact).first()

        if client:
            client.name = name
            client.address = address
            client.zone_id = zone_id
            db.commit()
            db.refresh(client)
            return client

        client = Client(
            name=name,
            contact=contact,
            address=address,
            zone_id=zone_id,
        )
        db.add(client)
        db.commit()
        db.refresh(client)
        return client
    def create_visit_from_state(
    self,
    db: Session,
    state: ConversationState,
) -> Visit:
        if state.selected_option_index is None:
            raise HTTPException(status_code=400, detail="No hay una opción seleccionada")

        if state.selected_option_index >= len(state.offered_options):
            raise HTTPException(status_code=400, detail="La opción seleccionada no es válida")

        selected = state.offered_options[state.selected_option_index]

        if not state.service_id:
            if not state.service_name:
                raise HTTPException(status_code=400, detail="No hay servicio definido")
            state.service_id = self.resolve_service_id(db, state.service_name)

        zone_id = self.resolve_zone_id(db, state.zone or "")

        if state.client_id:
            client = db.query(Client).filter(Client.id == state.client_id).first()
            if client is None:
                raise HTTPException(status_code=404, detail="Cliente no encontrado")
        else:
            client = self.get_or_create_client(
                db,
                name=state.client_name or "",
                contact=state.client_contact or "",
                address=state.address or "",
                zone_id=zone_id,
            )
            state.client_id = client.id

        starts_at = datetime.fromisoformat(selected.starts_at)
        ends_at = datetime.fromisoformat(selected.ends_at)

        if self.visit_conflicts(
            db=db,
            technician_id=selected.technician_id,
            starts_at=starts_at,
            ends_at=ends_at,
        ):
            raise HTTPException(
                status_code=409,
                detail="El horario seleccionado ya no está disponible"
            )

        visit = Visit(
            client_id=client.id,
            service_id=state.service_id,
            technician_id=selected.technician_id,
            status="scheduled",
            starts_at=starts_at,
            ends_at=ends_at,
            observations=state.problem_description,
        )

        db.add(visit)
        db.commit()
        db.refresh(visit)

        agenda_event = AgendaEvent(
            technician_id=selected.technician_id,
            visit_id=visit.id,
            starts_at=starts_at,
            ends_at=ends_at,
            event_type="visit",
        )
        db.add(agenda_event)
        db.commit()

        # Sincronizar con Google Calendar (best-effort)
        try:
            from app.services.calendar_service import create_visit_event
            from app.core.models import Technician as _Tech, Client as _Client
            from app.core.database import SessionLocal as _SessionLocal

            cal_db = _SessionLocal()
            try:
                tech = cal_db.query(_Tech).filter(_Tech.id == selected.technician_id).first()
                cal_client = cal_db.query(_Client).filter(_Client.id == client.id).first()
                if tech and tech.google_calendar_id and cal_client:
                    event_id = create_visit_event(
                        technician_google_calendar_id=tech.google_calendar_id,
                        technician_name=tech.name,
                        client_name=cal_client.name,
                        client_address=cal_client.address,
                        service_name=state.service_name or "",
                        starts_at=starts_at,
                        ends_at=ends_at,
                        observations=state.problem_description,
                    )
                    if event_id:
                        cal_db.query(Visit).filter(Visit.id == visit.id).update(
                            {"google_calendar_event_id": event_id}
                        )
                        cal_db.commit()
                        print(f"[ConversationManager] Google Calendar event_id={event_id} ✓")
                    else:
                        print(f"[ConversationManager] create_visit_event retornó None")
            except Exception as _cal_inner:
                cal_db.rollback()
                print(f"[ConversationManager] Google Calendar sync falló: {_cal_inner}")
                import traceback; traceback.print_exc()
            finally:
                cal_db.close()
        except Exception as _cal_exc:
            print(f"[ConversationManager] Google Calendar sync error inesperado: {_cal_exc}")

        state.step = "completed"
        return visit

    def visit_conflicts(
        self,
        db: Session,
        technician_id: int,
        starts_at: datetime,
        ends_at: datetime,
    ) -> bool:
        """Determina si el técnico tiene conflicto de agenda."""
        return technician_has_conflict(db, technician_id, starts_at, ends_at)

    
    def handle_booking_confirmation(
        self,
        db: Session,
        state: ConversationState,
        user_message: str,
    ) -> dict:
        if state.step != "awaiting_slot_confirmation":
            return {
                "state": state,
                "status": "noop",
                "response_text": "",
                "visit": None,
            }

        user_action = self.infer_user_action(state, user_message)

        if user_action.action == "reject_booking":
            state.selected_option_index = None
            state.step = "showing_options"
            response_text = "Entendido. De las opciones mostradas, ¿cuál prefieres?"
            state.last_agent_message = response_text
            return {
                "state": state,
                "status": "selection_rejected",
                "response_text": response_text,
                "visit": None,
            }

        if user_action.action != "confirm_booking":
            response_text = "¿Confirmas esta opción? Puedes responder 'sí' o indicarme otra alternativa."
            state.last_agent_message = response_text
            return {
                "state": state,
                "status": "awaiting_confirmation",
                "response_text": response_text,
                "visit": None,
            }

        state.step = "ready_to_book"

        visit = self.create_visit_from_state(db, state)

        response_text = (
            f"Tu visita fue agendada correctamente.\n"
            f"ID de visita: {visit.id}\n"
            f"Fecha y hora: {self._format_friendly_datetime(visit.starts_at)} a {self._format_friendly_time(visit.ends_at)}"
        )
        state.last_agent_message = response_text

        return {
            "state": state,
            "status": "booked",
            "response_text": response_text,
            "visit": visit,
        }