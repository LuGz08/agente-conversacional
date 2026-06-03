"""

Este módulo contiene la lógica principal para generar opciones de horarios disponibles para técnicos
en función de la zona, servicio solicitado, fecha y ventana horaria indicada por el cliente.

"""
from datetime import datetime, date, time, timedelta
from sqlalchemy.orm import Session

from app.core.models import (
    Zone,
    Service,
    ServiceSkill,
    Technician,
    TechnicianSkill,
    AgendaEvent,
    Visit,
)

BUFFER_MINUTES = 30


# ---------------------------------------------------------
# Códigos de estado estructurados para generate_slots
# ---------------------------------------------------------
class SlotResultStatus:
    FOUND = "found"
    ZONE_MISSING = "zone_missing"
    ZONE_NOT_FOUND = "zone_not_found"
    SERVICE_MISSING = "service_missing"
    SERVICE_NOT_FOUND = "service_not_found"
    SERVICE_MISCONFIGURED = "service_misconfigured"
    NO_TECHNICIANS = "no_technicians"
    NO_QUALIFIED_TECHNICIANS = "no_qualified_technicians"
    ALL_BUSY = "all_busy"


# ---------------------------------------------------------
# convertir texto HH:MM a objeto time
# ---------------------------------------------------------
def parse_hour(hour_text: str) -> time:
    """
    Convierte una hora en formato texto HH:MM
    a un objeto datetime.time.
    """
    try:
        return datetime.strptime(hour_text.strip(), "%H:%M").time()
    except ValueError:
        raise ValueError("Formato de hora inválido. Usa HH:MM (ej: 09:30)")


# ---------------------------------------------------------
# convertir texto YYYY-MM-DD a objeto date
# ---------------------------------------------------------
def parse_date(date_value) -> date:
    """
    Normaliza la fecha para que siempre quede como objeto date.

    Acepta:
    - datetime.date
    - datetime.datetime
    - string en formato YYYY-MM-DD
    - string en formato DD-MM-YYYY
    - string en formato YYYY/MM/DD
    """

    # Si ya viene como datetime, extraemos solo la fecha
    if isinstance(date_value, datetime):
        return date_value.date()

    # Si ya viene como date, la retornamos tal cual
    if isinstance(date_value, date):
        return date_value

    # Si viene como texto, intentamos varios formatos
    if isinstance(date_value, str):
        date_text = date_value.strip()

        possible_formats = [
            "%Y-%m-%d",  # 2026-03-16
            "%d-%m-%Y",  # 16-03-2026
            "%Y/%m/%d",  # 2026/03/16
        ]

        for fmt in possible_formats:
            try:
                return datetime.strptime(date_text, fmt).date()
            except ValueError:
                continue

        raise ValueError(
            "Formato de fecha inválido. Usa YYYY-MM-DD (ej: 2026-03-16)."
        )

    # Si no entra en ninguno de los casos anteriores, lanzamos error controlado
    raise ValueError(
        f"La fecha recibida no tiene un formato válido. Valor recibido: {date_value!r}"
    )


# ---------------------------------------------------------
# revisar si dos intervalos se superponen
# ---------------------------------------------------------
def overlaps(start_a, end_a, start_b, end_b):
    """
    Retorna True si dos intervalos de tiempo se superponen.
    """
    return start_a < end_b and start_b < end_a


# ---------------------------------------------------------
# verificar conflictos en agenda
# ---------------------------------------------------------
def technician_has_conflict(db: Session, technician_id: int, start: datetime, end: datetime):
    """
    Verifica si un técnico ya tiene un evento en agenda
    que choque con el bloque horario solicitado.
    Además considera un buffer de seguridad antes y después.
    """
    events = (
        db.query(AgendaEvent)
        .filter(AgendaEvent.technician_id == technician_id)
        .all()
    )

    buffer = timedelta(minutes=BUFFER_MINUTES)

    for ev in events:
        busy_start = ev.starts_at - buffer
        busy_end = ev.ends_at + buffer

        if overlaps(start, end, busy_start, busy_end):
            return True

    return False


# ---------------------------------------------------------
# contar visitas confirmadas del técnico en un día
# ---------------------------------------------------------
def count_daily_visits(db: Session, technician_id: int, target_date: date) -> int:
    """
    Cuenta las visitas no canceladas que tiene un técnico
    en una fecha específica.
    """
    day_start = datetime.combine(target_date, time.min)
    day_end = datetime.combine(target_date, time.max)

    return (
        db.query(Visit)
        .filter(
            Visit.technician_id == technician_id,
            Visit.starts_at >= day_start,
            Visit.starts_at <= day_end,
            Visit.status != "cancelled",
        )
        .count()
    )


# ---------------------------------------------------------
# obtener skills requeridas por servicio
# ---------------------------------------------------------
def get_required_skills(db: Session, service_id: int):
    """
    Obtiene el conjunto de skill_id requeridos
    para ejecutar un servicio.
    """
    links = (
        db.query(ServiceSkill)
        .filter(ServiceSkill.service_id == service_id)
        .all()
    )

    return {link.skill_id for link in links}


# ---------------------------------------------------------
# obtener skills de un técnico
# ---------------------------------------------------------
def get_technician_skills(db: Session, technician_id: int):
    """
    Obtiene el conjunto de skill_id que posee un técnico.
    """
    links = (
        db.query(TechnicianSkill)
        .filter(TechnicianSkill.technician_id == technician_id)
        .all()
    )

    return {link.skill_id for link in links}


# ---------------------------------------------------------
# obtiene lista de servicios para dar a usuario
# ---------------------------------------------------------
def get_all_service_names(db: Session) -> list[str]:
    """
    Retorna todos los nombres de servicios disponibles
    ordenados alfabéticamente.
    """
    services = db.query(Service).order_by(Service.name.asc()).all()
    return [service.name for service in services]


# ---------------------------------------------------------
# generar slots
# ---------------------------------------------------------
def generate_slots(
    db: Session,
    zone_name: str,
    service_name: str,
    target_date,
    window_start: str,
    window_end: str,
):
    """
    Genera opciones de horarios disponibles para técnicos,
    considerando:
    - zona
    - servicio
    - skills requeridas
    - horario solicitado por el cliente
    - horario laboral del técnico
    - conflictos existentes en agenda
    """

    # -----------------------------------------------------
    # Validar zona recibida
    # -----------------------------------------------------
    if not zone_name or not zone_name.strip():
        return {
            "status": SlotResultStatus.ZONE_MISSING,
            "options": [],
            "message": "No se pudo identificar la zona del cliente.",
            "available_services": [],
        }

    # Buscar la zona usando coincidencia exacta (case-insensitive).
    # Los wildcards "%x%" son no deterministas cuando múltiples zonas
    # comparten raíz de nombre (ej: "Villarrica" y "Villarrica Sur").
    zone = db.query(Zone).filter(
        Zone.name.ilike(zone_name.strip())
    ).first()

    if not zone:
        available_zones = [z.name for z in db.query(Zone).order_by(Zone.name).all()]
        return {
            "status": SlotResultStatus.ZONE_NOT_FOUND,
            "options": [],
            "message": f"No se encontró la zona '{zone_name}'. Zonas disponibles: {', '.join(available_zones)}",
            "available_services": [],
        }

    # -----------------------------------------------------
    # Validar servicio recibido
    # -----------------------------------------------------
    if not service_name or not service_name.strip():
        return {
            "status": SlotResultStatus.SERVICE_MISSING,
            "options": [],
            "message": "No se pudo identificar el servicio solicitado.",
            "available_services": get_all_service_names(db),
        }

    # Buscar servicio usando coincidencia exacta (case-insensitive).
    service = db.query(Service).filter(
        Service.name.ilike(service_name.strip())
    ).first()

    if not service:
        return {
            "status": SlotResultStatus.SERVICE_NOT_FOUND,
            "options": [],
            "message": "El servicio ingresado no existe. Estos son los servicios disponibles:",
            "available_services": get_all_service_names(db),
        }

    # -----------------------------------------------------
    # Normalizar fecha y horas
    # -----------------------------------------------------
    target_date = parse_date(target_date)
    window_start_time = parse_hour(window_start)
    window_end_time = parse_hour(window_end)

    if window_start_time >= window_end_time:
        raise ValueError("La hora inicio debe ser menor que la hora fin")

    # -----------------------------------------------------
    # Obtener skills requeridas por el servicio
    # -----------------------------------------------------
    required_skills = get_required_skills(db, service.id)

    if not required_skills:
        return {
            "status": SlotResultStatus.SERVICE_MISCONFIGURED,
            "options": [],
            "message": "El servicio no tiene skills asociadas configuradas.",
            "available_services": [],
        }

    # -----------------------------------------------------
    # Buscar técnicos activos de la zona
    # -----------------------------------------------------
    technicians = (
        db.query(Technician)
        .filter(
            Technician.zone_id == zone.id,
            Technician.active == True
        )
        .all()
    )

    if not technicians:
        return {
            "status": SlotResultStatus.NO_TECHNICIANS,
            "options": [],
            "message": f"No hay técnicos activos disponibles en la zona '{zone.name}'.",
            "available_services": [],
        }

    duration = timedelta(minutes=service.duration_minutes)
    options = []
    qualified_count = 0

    # -----------------------------------------------------
    # Evaluar técnicos y generar bloques posibles
    # -----------------------------------------------------
    for tech in technicians:
        tech_skills = get_technician_skills(db, tech.id)

        # El técnico debe cumplir todas las skills requeridas
        if not required_skills.issubset(tech_skills):
            continue

        qualified_count += 1

        # Verificar si el técnico ya alcanzó su límite de visitas diarias
        daily_visits = count_daily_visits(db, tech.id, target_date)
        if daily_visits >= tech.max_daily_visits:
            continue

        # Ajustamos la ventana solicitada del cliente
        # al horario real de trabajo del técnico
        effective_start = max(tech.work_start, window_start_time)
        effective_end = min(tech.work_end, window_end_time)

        # Si no existe intersección horaria, seguimos con el siguiente técnico
        if effective_start >= effective_end:
            continue

        # Convertimos fecha + hora a datetime para construir slots
        start_dt = datetime.combine(target_date, effective_start)
        last_start = datetime.combine(target_date, effective_end) - duration

        while start_dt <= last_start:
            end_dt = start_dt + duration

            # Solo agregamos el slot si no hay conflicto en agenda
            if not technician_has_conflict(db, tech.id, start_dt, end_dt):
                options.append(
                    {
                        "technician_id": tech.id,
                        "technician_name": tech.name,
                        "starts_at": start_dt.isoformat(),
                        "ends_at": end_dt.isoformat(),
                    }
                )

            # Avanzamos en bloques de 30 minutos
            start_dt += timedelta(minutes=30)

    # Ordenar por hora de inicio
    options.sort(key=lambda x: x["starts_at"])

    if options:
        status = SlotResultStatus.FOUND
        message = "Encontré opciones disponibles."
    elif qualified_count == 0:
        status = SlotResultStatus.NO_QUALIFIED_TECHNICIANS
        message = f"No hay técnicos capacitados para '{service.name}' en la zona '{zone.name}'. El servicio no está disponible en esa área actualmente."
    else:
        status = SlotResultStatus.ALL_BUSY
        message = f"Los técnicos de '{zone.name}' están ocupados o fuera de horario para '{service.name}' en la fecha y ventana horaria solicitadas. Intenta con otra fecha u horario."

    return {
        "status": status,
        "options": select_diverse_options(options, count=3, min_gap_minutes=60),
        "message": message,
        "available_services": [],
    }


# ---------------------------------------------------------
# seleccionar opciones variadas (no agrupadas)
# ---------------------------------------------------------
def select_diverse_options(options: list, count: int = 3, min_gap_minutes: int = 60) -> list:
    """
    Selecciona hasta `count` slots intentando maximizar la variedad:
    - Primero elige el slot más temprano de cada técnico distinto.
    - Luego rellena con slots de cualquier técnico que estén
      al menos min_gap_minutes separados de los ya seleccionados.
    """
    if not options:
        return []

    selected = []
    used_tech_ids = set()
    min_gap = timedelta(minutes=min_gap_minutes)

    # Primera pasada: el slot más temprano por técnico
    for opt in options:
        if len(selected) >= count:
            break
        if opt["technician_id"] not in used_tech_ids:
            selected.append(opt)
            used_tech_ids.add(opt["technician_id"])

    # Segunda pasada: rellena con slots suficientemente separados
    if len(selected) < count:
        for opt in options:
            if len(selected) >= count:
                break
            if opt in selected:
                continue
            opt_start = datetime.fromisoformat(opt["starts_at"])
            too_close = any(
                abs(
                    (opt_start - datetime.fromisoformat(s["starts_at"])).total_seconds()
                ) < min_gap.total_seconds()
                for s in selected
            )
            if not too_close:
                selected.append(opt)

    selected.sort(key=lambda x: x["starts_at"])
    return selected