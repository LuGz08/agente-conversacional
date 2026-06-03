import re
from datetime import date, datetime, timedelta


# ---------------------------------------------------------
# Mapeo de días de la semana
# ---------------------------------------------------------

WEEKDAYS = {
    "lunes": 0,
    "martes": 1,
    "miercoles": 2,
    "miércoles": 2,
    "jueves": 3,
    "viernes": 4,
    "sabado": 5,
    "sábado": 5,
    "domingo": 6,
}


# ---------------------------------------------------------
# Mapeo de ventanas horarias semánticas
# NOTA: "mañana"/"manana" se manejan como frases en
# parse_named_window para evitar colisión con la fecha
# relativa "mañana" (tomorrow).
# ---------------------------------------------------------

TIME_WINDOWS = {
    "tarde": ("14:00", "18:00"),
    "mediodia": ("12:00", "14:00"),
    "mediodía": ("12:00", "14:00"),
    "temprano": ("09:00", "11:00"),
    "despues de almuerzo": ("15:00", "18:00"),
    "después de almuerzo": ("15:00", "18:00"),
}


# ---------------------------------------------------------
# Utilidades
# ---------------------------------------------------------

def next_weekday(base_date: date, target_weekday: int) -> date:
    """
    Devuelve la próxima fecha correspondiente
    al día de la semana solicitado.
    """
    days_ahead = target_weekday - base_date.weekday()

    if days_ahead < 0:
        days_ahead += 7

    return base_date + timedelta(days=days_ahead)


def normalize_hour(hour_text: str) -> str:
    """
    Convierte expresiones como:
    9 → 09:00
    9:30 → 09:30
    """
    hour_text = hour_text.strip().lower().replace(".", ":")

    if ":" not in hour_text:
        return f"{int(hour_text):02d}:00"

    hour, minute = hour_text.split(":")
    return f"{int(hour):02d}:{int(minute):02d}"


# ---------------------------------------------------------
# Parsing de rangos explícitos
# ---------------------------------------------------------

def parse_explicit_range(text: str):

    text = text.lower()

    patterns = [
        r"entre\s+(\d{1,2}(?::\d{2})?)\s+y\s+(\d{1,2}(?::\d{2})?)",
        r"de\s+(\d{1,2}(?::\d{2})?)\s+a\s+(\d{1,2}(?::\d{2})?)",
        r"desde\s+las?\s+(\d{1,2}(?::\d{2})?)\s+hasta\s+las?\s+(\d{1,2}(?::\d{2})?)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text)

        if match:
            start = normalize_hour(match.group(1))
            end = normalize_hour(match.group(2))

            return start, end

    return None


# ---------------------------------------------------------
# Parsing de fechas relativas
# ---------------------------------------------------------

def parse_relative_date(text: str, today: date):

    text = text.lower()

    if "hoy" in text:
        return today

    if "pasado mañana" in text or "pasado manana" in text:
        return today + timedelta(days=2)

    # "próxima semana" / "semana que viene" → lunes de la próxima semana,
    # pero si el texto también menciona un día concreto (ej: "próxima semana lunes")
    # se devuelve ese día dentro de la semana siguiente.
    if re.search(r"pr[oó]xima\s+semana|semana\s+que\s+viene", text):
        days_until_monday = (7 - today.weekday()) % 7
        if days_until_monday == 0:
            days_until_monday = 7
        next_monday = today + timedelta(days=days_until_monday)
        for day_name, weekday_num in WEEKDAYS.items():
            if day_name in text:
                return next_weekday(next_monday, weekday_num)
        return next_monday

    # Priorizar días de la semana para no confundir "mañana" (ventana horaria)
    # en frases como "este lunes en la mañana".
    for day_name, weekday_num in WEEKDAYS.items():
        if day_name in text:
            return next_weekday(today, weekday_num)

    # Detectar fecha relativa solo cuando indica el día siguiente
    # (y no cuando se usa como ventana de tiempo "en la mañana").
    if re.search(r"\b(?:mañana|manana)\b", text) and not re.search(r"\b(?:en|por)\s+la\s+(?:mañana|manana)\b", text):
        return today + timedelta(days=1)

    return None


# ---------------------------------------------------------
# Parsing de ventanas de tiempo
# ---------------------------------------------------------

def parse_named_window(text: str):

    text = text.lower()

    # Frases "en la mañana" / "por la mañana" → ventana mañana
    # Se comprueba ANTES que las claves sueltas del dict para que no
    # colisionen con la fecha relativa "mañana" (tomorrow).
    if re.search(r"(?:en|por)\s+la\s+(?:mañana|manana)", text):
        return "09:00", "13:00"

    for label, (start, end) in TIME_WINDOWS.items():

        if label in text:
            return start, end

    # después de las X
    match = re.search(r"despu[eé]s de las?\s+(\d{1,2}(?::\d{2})?)", text)
    if match:
        start = normalize_hour(match.group(1))
        return start, "18:00"

    # antes de las X
    match = re.search(r"antes de las?\s+(\d{1,2}(?::\d{2})?)", text)
    if match:
        end = normalize_hour(match.group(1))
        return "09:00", end

    return None


# ---------------------------------------------------------
# Función principal
# ---------------------------------------------------------

def parse_time_expression(text: str, today: date | None = None):

    if today is None:
        today = date.today()

    parsed_date = parse_relative_date(text, today)

    explicit_range = parse_explicit_range(text)
    named_window = parse_named_window(text)

    if explicit_range:
        window_start, window_end = explicit_range

    elif named_window:
        window_start, window_end = named_window

    else:
        window_start, window_end = None, None

    return {
        "target_date": parsed_date.isoformat() if parsed_date else None,
        "window_start": window_start,
        "window_end": window_end,
    }


# ---------------------------------------------------------
# Normalizadores canónicos de fecha y hora
# Úsalos en cualquier capa que reciba valores mixtos
# (strings, date, datetime) y necesite un formato uniforme.
# ---------------------------------------------------------

def extract_hhmm(value: str) -> str | None:
    """
    Extrae HH:MM desde cualquier string que contenga una hora.
    Acepta: "09:00", "09:00:00", "2026-03-12 09:00:00", "2026-03-12T09:00:00".
    Retorna None si no encuentra una hora válida.
    """
    m = re.search(r'(\d{1,2}):(\d{2})(?::\d{2})?', str(value))
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return None


def extract_date_str(value) -> str | None:
    """
    Normaliza cualquier representación de fecha a "YYYY-MM-DD".
    Acepta: date, datetime, "YYYY-MM-DD", "YYYY-MM-DD HH:MM:SS", "YYYY-MM-DDTHH:MM:SS".
    Retorna None si no puede resolverse.
    """
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        m = re.match(r'(\d{4}-\d{2}-\d{2})', value.strip())
        if m:
            return m.group(1)
    return None