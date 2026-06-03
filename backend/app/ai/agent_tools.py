from __future__ import annotations

from difflib import get_close_matches
import unicodedata
from typing import Optional, Any
from datetime import datetime

from langchain.tools import tool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.utils.basic_extractor import extract_basic_entities
from app.core.models import Service, Zone, Client, ClienteProducto, Producto, TipoProducto, Marca, Modelo, Visit, AgendaEvent
from app.services.scheduler import generate_slots, get_all_service_names, parse_date, parse_hour, SlotResultStatus
from app.schemas.availability import AvailabilityRequest
from app.utils.time_parser import parse_time_expression


# =============================================================================
# HELPERS INTERNOS
# =============================================================================

def _normalize_text(value: str) -> str:
    value = value.strip().lower()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(value.split())


def _get_zone_names(db: Session) -> list[str]:
    zones = db.query(Zone).order_by(Zone.name.asc()).all()
    return [z.name for z in zones]


def _get_service_names(db: Session) -> list[str]:
    # reutiliza tu scheduler
    return get_all_service_names(db)


def _resolve_name(query: str, options: list[str], entity_label: str) -> dict:
    """
    Resuelve un texto del usuario contra una lista de opciones reales de BD.
    Retorna match exacto, parcial, ambiguo o sugerencias por similitud.
    """
    if not query or not query.strip():
        return {
            "success": False,
            "status": f"{entity_label}_missing",
            "message": f"No se indicó {entity_label}.",
            "query": query,
            "matches": [],
            "resolved_name": None,
        }

    q_norm = _normalize_text(query)

    normalized_map: dict[str, list[str]] = {}
    for item in options:
        key = _normalize_text(item)
        normalized_map.setdefault(key, []).append(item)

    # 1) Exacto normalizado
    if q_norm in normalized_map:
        matches = normalized_map[q_norm]
        return {
            "success": True,
            "status": "matched",
            "message": f"{entity_label.capitalize()} reconocida correctamente.",
            "query": query,
            "matches": matches,
            "resolved_name": matches[0],
            "match_strategy": "exact",
        }

    # 2) Parcial / contiene
    partial_matches = [
        item for item in options
        if q_norm in _normalize_text(item) or _normalize_text(item) in q_norm
    ]

    if len(partial_matches) == 1:
        return {
            "success": True,
            "status": "matched",
            "message": f"{entity_label.capitalize()} resuelta por coincidencia parcial.",
            "query": query,
            "matches": partial_matches,
            "resolved_name": partial_matches[0],
            "match_strategy": "partial",
        }

    if len(partial_matches) > 1:
        return {
            "success": False,
            "status": f"{entity_label}_ambiguous",
            "message": f"El texto '{query}' coincide con varias {entity_label}s.",
            "query": query,
            "matches": partial_matches[:5],
            "resolved_name": None,
            "match_strategy": "partial_ambiguous",
        }

    # 3) Fuzzy
    normalized_keys = list(normalized_map.keys())
    close_keys = get_close_matches(q_norm, normalized_keys, n=5, cutoff=0.55)
    suggestions: list[str] = []
    for key in close_keys:
        suggestions.extend(normalized_map[key])

    suggestions = suggestions[:5]

    if suggestions:
        return {
            "success": False,
            "status": f"{entity_label}_not_found",
            "message": f"No encontré una {entity_label} exacta para '{query}', pero sí sugerencias cercanas.",
            "query": query,
            "matches": suggestions,
            "resolved_name": None,
            "match_strategy": "fuzzy",
        }

    return {
        "success": False,
        "status": f"{entity_label}_not_found",
        "message": f"No encontré ninguna {entity_label} para '{query}'.",
        "query": query,
        "matches": [],
        "resolved_name": None,
        "match_strategy": "none",
    }


def _format_validation_errors(exc: ValidationError) -> list[dict]:
    errors = []
    for err in exc.errors():
        errors.append(
            {
                "field": ".".join(str(x) for x in err.get("loc", [])),
                "message": err.get("msg", "Error de validación"),
            }
        )
    return errors


def _validate_and_normalize_booking_request(
    db: Session,
    zone_name: str,
    service_name: str,
    target_date: str,
    window_start: str,
    window_end: str,
) -> dict:
    """
    Valida de forma unificada:
    - parsea fechas/horarios relativos (ej: "viernes de esta semana en la tarde")
    - formato y normalización de fecha/hora
    - existencia/resolución de zona
    - existencia/resolución de servicio
    - reglas del schema AvailabilityRequest
    """
    
    # =====================================================================
    # PASO 1: PARSEAR FECHAS/HORARIOS RELATIVOS
    # =====================================================================
    try:
        target_date, window_start, window_end = _parse_relative_time_input(
            target_date=target_date,
            window_start=window_start,
            window_end=window_end,
        )
    except Exception as e:
        print(f"[PARSE TIME] Error al parsear entrada temporal: {e}")
        # Continuar con los valores originales si el parsing falla
        pass

    try:
        normalized_date = parse_date(target_date).isoformat()
    except Exception as e:
        return {
            "success": False,
            "status": "invalid_date",
            "message": str(e),
            "normalized_request": None,
        }

    try:
        normalized_start = parse_hour(window_start).strftime("%H:%M")
        normalized_end = parse_hour(window_end).strftime("%H:%M")
    except Exception as e:
        return {
            "success": False,
            "status": "invalid_time",
            "message": str(e),
            "normalized_request": None,
        }

    zone_result = _resolve_name(zone_name, _get_zone_names(db), "zona")
    if not zone_result["success"]:
        return {
            "success": False,
            "status": zone_result["status"],
            "message": zone_result["message"],
            "matches": zone_result["matches"],
            "normalized_request": None,
        }

    service_result = _resolve_name(service_name, _get_service_names(db), "servicio")
    if not service_result["success"]:
        return {
            "success": False,
            "status": service_result["status"],
            "message": service_result["message"],
            "matches": service_result["matches"],
            "normalized_request": None,
        }

    try:
        payload = AvailabilityRequest(
            zone=zone_result["resolved_name"],
            service_name=service_result["resolved_name"],
            target_date=normalized_date,
            window_start=normalized_start,
            window_end=normalized_end,
        )
    except ValidationError as e:
        return {
            "success": False,
            "status": "invalid_request",
            "message": "La solicitud no pasó las validaciones del esquema.",
            "errors": _format_validation_errors(e),
            "normalized_request": None,
        }

    return {
        "success": True,
        "status": "valid",
        "message": "Solicitud validada correctamente.",
        "normalized_request": payload.model_dump(),
    }


def _classify_scheduler_result(result: dict) -> str:
    """
    Lee el campo 'status' estructurado que generate_slots incluye en todos sus
    retornos. El string matching queda como fallback defensivo para resultados
    de código legado o tests que no incluyan el campo.
    """
    structured = result.get("status")
    if structured:
        return structured

    # Fallback defensivo (no debería alcanzarse en código nuevo)
    if result.get("options"):
        return SlotResultStatus.FOUND
    return "unknown"


def _parse_relative_time_input(
    target_date: str,
    window_start: str,
    window_end: str,
) -> tuple[str, str, str]:
    """
    Procesa inputs que pueden contener fechas/horarios relativos
    (ejemplo: "viernes de esta semana en la tarde").
    
    Usa parse_time_expression para convertir expresiones relativas a valores concretos.
    
    Returns:
        (target_date, window_start, window_end) con valores procesados
    """
    # Combinar target_date + window_start + window_end en un texto único
    combined_text = f"{target_date} {window_start} {window_end}".strip()
    
    # Usar parse_time_expression para procesar todo junto
    parsed = parse_time_expression(combined_text)
    
    # Extraer los valores procesados
    result_date = parsed.get("target_date") or target_date
    result_start = parsed.get("window_start") or window_start
    result_end = parsed.get("window_end") or window_end
    
    return result_date, result_start, result_end


# =============================================================================
# SCHEMAS DE ENTRADA PARA TOOLS
# =============================================================================

class MessageInput(BaseModel):
    message: str = Field(
        ...,
        description="Mensaje libre escrito por el usuario, por ejemplo: 'Hola, necesito arreglar mi lavadora en Villarrica mañana en la mañana'.",
    )


class OptionalQueryInput(BaseModel):
    query: Optional[str] = Field(
        default=None,
        description="Texto libre para buscar o resolver una coincidencia. Si se omite, retorna el catálogo completo.",
    )


class BookingRequestInput(BaseModel):
    zone_name: str = Field(..., description="Zona o comuna solicitada por el usuario.")
    service_name: str = Field(..., description="Servicio solicitado por el usuario.")
    target_date: str = Field(
        ...,
        description="Fecha deseada. Acepta: fechas relativas como 'viernes de esta semana', 'mañana', 'hoy'; o bien YYYY-MM-DD, DD-MM-YYYY o YYYY/MM/DD.",
    )
    window_start: str = Field(
        ..., 
        description="Hora inicial. Acepta: franjas semánticas como 'tarde', 'mañana', 'mediodía'; o bien HH:MM.",
    )
    window_end: str = Field(
        ..., 
        description="Hora final. Acepta: franjas semánticas como 'tarde', 'mañana', 'mediodía'; o bien HH:MM.",
    )


class DateValidationInput(BaseModel):
    date_string: str = Field(
        ...,
        description="Fecha a validar. Acepta YYYY-MM-DD, DD-MM-YYYY o YYYY/MM/DD.",
    )


class RutInput(BaseModel):
    rut: str = Field(
        ...,
        description="RUT del cliente a buscar en la base de datos, ej: '12345678-9'.",
    )


class ProductQueryInput(BaseModel):
    rut: str = Field(..., description="RUT del cliente ya identificado.")
    product_query: str = Field(
        ...,
        description="Descripción del producto que menciona el usuario: puede incluir tipo, marca, modelo u otras características.",
    )


class ProblemDescriptionInput(BaseModel):
    description: str = Field(
        ...,
        description="Descripción textual del problema o falla que reporta el usuario sobre su producto.",
    )


class BookVisitInput(BaseModel):
    technician_id: int = Field(..., description="ID del técnico seleccionado, tomado del resultado de search_available_slots.")
    starts_at: str = Field(..., description="Fecha y hora de inicio en formato ISO, ej: '2026-03-31T09:00:00'.")
    ends_at: str = Field(..., description="Fecha y hora de fin en formato ISO, ej: '2026-03-31T10:00:00'.")


class VisitIdInput(BaseModel):
    visit_id: int = Field(..., description="ID de la visita a operar, obtenido de get_client_visits.")


class SetRescheduleVisitInput(BaseModel):
    visit_id: int = Field(..., description="ID de la visita que el usuario desea reagendar, obtenido de get_client_visits.")


class RescheduleVisitInput(BaseModel):
    visit_id: int = Field(..., description="ID de la visita a reagendar (obtenido de get_client_visits o del estado guardado con set_reschedule_visit_id).")
    technician_id: int = Field(..., description="ID del técnico del nuevo horario (tomado de search_available_slots).")
    starts_at: str = Field(..., description="Nueva fecha y hora de inicio en formato ISO, ej: '2026-04-15T09:00:00'.")
    ends_at: str = Field(..., description="Nueva fecha y hora de fin en formato ISO, ej: '2026-04-15T10:00:00'.")


# =============================================================================
# FACTORY DE TOOLS
# =============================================================================

def create_agent_tools(db: Session, mutable_state: Optional[Any] = None) -> list:
    # -------------------------------------------------------------------------
    # TOOL 1.5: DETECTAR ZONA EN MENSAJE LIBRE (más inteligente)
    # -------------------------------------------------------------------------
    @tool(args_schema=MessageInput)
    def detect_zone_in_message(message: str) -> dict:
        """
        Busca y resuelve zonas mencionadas en el mensaje del usuario.
        Más inteligente que regex básico: busca patrones comunes y usa fuzzy matching.

        Útil cuando el agente sospecha que hay una zona mencionada pero
        extract_booking_context no la detectó.
        """
        try:
            import re

            # Patrones comunes para detectar zonas/comunas
            zone_patterns = [
                r'\b(?:en|para|a)\s+([A-Z][a-záéíóúñ]+(?:\s+[A-Z][a-záéíóúñ]+)*)\b',  # "en Villarrica", "para Las Condes"
                r'\b([A-Z][a-záéíóúñ]+(?:\s+[A-Z][a-záéíóúñ]+)*)\b',  # Nombres propios de comunas
                r'\b(?:zona|comuna|sector)\s+(?:de\s+)?([A-Z][a-záéíóúñ]+(?:\s+[A-Z][a-záéíóúñ]+)*)\b',  # "zona de Villarrica"
            ]

            detected_zones = []
            for pattern in zone_patterns:
                matches = re.findall(pattern, message, re.IGNORECASE | re.UNICODE)
                detected_zones.extend(matches)

            # Limpiar duplicados y normalizar
            unique_zones = list(set(detected_zones))
            zones_db = _get_zone_names(db)

            results = []
            for detected in unique_zones:
                resolution = _resolve_name(detected, zones_db, "zona")
                if resolution["success"] or resolution["matches"]:
                    results.append({
                        "detected_text": detected,
                        "resolution": resolution
                    })

            # Si encontramos alguna zona válida, retornamos la mejor
            successful_resolutions = [r for r in results if r["resolution"]["success"]]
            if successful_resolutions:
                best = successful_resolutions[0]  # Tomar la primera exitosa
                
                # Actualizar estado mutable si está disponible
                if mutable_state is not None and best["resolution"]["resolved_name"]:
                    current_zone = mutable_state.get("zone")
                    if current_zone != best["resolution"]["resolved_name"]:
                        mutable_state.update(zone=best["resolution"]["resolved_name"])
                        print(f"[TOOL] detect_zone_in_message actualizó zona: {best['resolution']['resolved_name']}")
                
                return {
                    "success": True,
                    "status": "zone_detected",
                    "zone": best["resolution"]["resolved_name"],
                    "detected_from": best["detected_text"],
                    "confidence": "high",
                    "all_candidates": [r["resolution"]["resolved_name"] for r in successful_resolutions]
                }

            # Si no hay exitosas pero hay sugerencias, tomar la primera sugerencia
            suggested_resolutions = [r for r in results if r["resolution"]["matches"]]
            if suggested_resolutions:
                best = suggested_resolutions[0]
                
                # NO actualizar mutable_state con sugerencias sin confirmar:
                # la zona sugerida debe ser validada explícitamente por el agente.
                
                return {
                    "success": False,
                    "status": "zone_suggested",
                    "zone": best["resolution"]["matches"][0],
                    "detected_from": best["detected_text"],
                    "confidence": "medium",
                    "suggestions": best["resolution"]["matches"]
                }

            return {
                "success": False,
                "status": "no_zone_detected",
                "message": "No se detectó ninguna zona conocida en el mensaje.",
                "detected_candidates": unique_zones,
                "available_zones": zones_db[:10]  # Mostrar primeras 10 como referencia
            }

        except Exception as e:
            return {
                "success": False,
                "status": "detection_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    @tool(args_schema=MessageInput)
    def extract_booking_context(message: str) -> dict:
        """
        Extrae datos básicos del mensaje del usuario y los contrasta con la BD.
        Útil cuando el usuario habla en lenguaje natural y el agente necesita
        saber qué ya se puede reutilizar antes de pedir más datos.

        Esta tool es más agresiva: intenta resolver zonas y servicios incluso
        si no hay match exacto, usando fuzzy matching.
        """
        try:
            raw = extract_basic_entities(message, db=db)

            normalized = dict(raw)

            # Zona: ser más agresivo en la resolución
            zone_resolution = None
            if raw.get("zone"):
                zone_resolution = _resolve_name(raw["zone"], _get_zone_names(db), "zona")
                if zone_resolution["success"]:
                    normalized["zone"] = zone_resolution["resolved_name"]
                elif zone_resolution["matches"]:  # Si hay sugerencias, tomar la primera
                    normalized["zone"] = zone_resolution["matches"][0]
                    zone_resolution["resolved_name"] = zone_resolution["matches"][0]
                    zone_resolution["success"] = True
                    zone_resolution["message"] = f"Zona resuelta por sugerencia: {zone_resolution['matches'][0]}"

            # Servicio: ser más agresivo también
            service_resolution = None
            if raw.get("service_name"):
                service_resolution = _resolve_name(
                    raw["service_name"],
                    _get_service_names(db),
                    "servicio",
                )
                if service_resolution["success"]:
                    normalized["service_name"] = service_resolution["resolved_name"]
                elif service_resolution["matches"]:  # Si hay sugerencias, tomar la primera
                    normalized["service_name"] = service_resolution["matches"][0]
                    service_resolution["resolved_name"] = service_resolution["matches"][0]
                    service_resolution["success"] = True
                    service_resolution["message"] = f"Servicio resuelto por sugerencia: {service_resolution['matches'][0]}"

            required_for_search = [
                "zone",
                "service_name",
                "target_date",
                "window_start",
                "window_end",
            ]
            missing_for_search = [
                field_name
                for field_name in required_for_search
                if not normalized.get(field_name)
            ]

            # Actualizar estado mutable si está disponible
            if mutable_state is not None:
                # Actualizar todos los campos extraídos del mensaje actual.
                # Se sobreescribe el valor anterior para que las correcciones
                # del usuario ("no, es Villarrica") sean efectivas.
                updates = {}
                for field in ["address", "zone", "service_name", "target_date", "window_start", "window_end"]:
                    if normalized.get(field):
                        updates[field] = normalized[field]
                
                if updates:
                    mutable_state.update(**updates)
                    print(f"[TOOL] extract_booking_context actualizó estado: {updates}")

            return {
                "success": True,
                "status": "context_extracted",
                "raw_extracted": raw,
                "normalized": normalized,
                "zone_resolution": zone_resolution,
                "service_resolution": service_resolution,
                "missing_for_search": missing_for_search,
                "ready_for_slot_search": len(missing_for_search) == 0,
            }
        except Exception as e:
            return {
                "success": False,
                "status": "extract_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 2: SERVICIOS DISPONIBLES / RESOLUCIÓN DE SERVICIO
    # -------------------------------------------------------------------------
    @tool(args_schema=OptionalQueryInput)
    def get_available_services(query: Optional[str] = None) -> dict:
        """
        Devuelve todos los servicios disponibles o intenta resolver un servicio
        específico a partir de texto libre del usuario.
        """
        try:
            services = _get_service_names(db)

            if not query:
                return {
                    "success": True,
                    "status": "catalog",
                    "services": services,
                    "count": len(services),
                }

            resolution = _resolve_name(query, services, "servicio")
            return {
                "success": resolution["success"],
                "status": resolution["status"],
                "message": resolution["message"],
                "query": query,
                "matches": resolution["matches"],
                "resolved_name": resolution["resolved_name"],
                "count": len(services),
            }
        except Exception as e:
            return {
                "success": False,
                "status": "services_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 3: ZONAS DISPONIBLES / RESOLUCIÓN DE ZONA
    # -------------------------------------------------------------------------
    @tool(args_schema=OptionalQueryInput)
    def search_zones(query: Optional[str] = None) -> dict:
        """
        Devuelve todas las zonas disponibles o intenta resolver una zona
        concreta desde texto libre del usuario.
        """
        try:
            zones = _get_zone_names(db)

            if not query:
                return {
                    "success": True,
                    "status": "catalog",
                    "zones": zones,
                    "count": len(zones),
                }

            resolution = _resolve_name(query, zones, "zona")

            # Si la zona fue resuelta exitosamente, actualizar mutable_state
            if resolution["success"] and mutable_state is not None and resolution["resolved_name"]:
                mutable_state.update(zone=resolution["resolved_name"])
                print(f"[TOOL] search_zones actualizó zona en mutable_state: {resolution['resolved_name']}")

            return {
                "success": resolution["success"],
                "status": resolution["status"],
                "message": resolution["message"],
                "query": query,
                "matches": resolution["matches"],
                "resolved_name": resolution["resolved_name"],
                "count": len(zones),
                "available_zones": zones if not resolution["success"] else [],
            }
        except Exception as e:
            return {
                "success": False,
                "status": "zones_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 4: VALIDACIÓN UNIFICADA DE LA SOLICITUD
    # -------------------------------------------------------------------------
    @tool(args_schema=BookingRequestInput)
    def validate_booking_request(
        zone_name: str,
        service_name: str,
        target_date: str,
        window_start: str,
        window_end: str,
    ) -> dict:
        """
        Valida y normaliza toda la solicitud de agenda en un solo paso.
        Esto evita que el agente desperdicie llamadas separadas para validar
        fecha, horas, servicio y zona por separado.
        """
        try:
            return _validate_and_normalize_booking_request(
                db=db,
                zone_name=zone_name,
                service_name=service_name,
                target_date=target_date,
                window_start=window_start,
                window_end=window_end,
            )
        except Exception as e:
            return {
                "success": False,
                "status": "validation_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 5: BÚSQUEDA DE CUPOS DISPONIBLES
    # -------------------------------------------------------------------------
    @tool(args_schema=BookingRequestInput)
    def search_available_slots(
        zone_name: str,
        service_name: str,
        target_date: str,
        window_start: str,
        window_end: str,
    ) -> dict:
        """
        Busca cupos disponibles, pero primero normaliza y valida la solicitud.
        Retorna estados más claros para que el agente sepa cómo continuar.
        """
        try:
            validation = _validate_and_normalize_booking_request(
                db=db,
                zone_name=zone_name,
                service_name=service_name,
                target_date=target_date,
                window_start=window_start,
                window_end=window_end,
            )

            if not validation["success"]:
                return validation

            request_data = validation["normalized_request"]
            
            # ===================================================================
            # ACTUALIZAR MUTABLE_STATE CON DATOS VALIDADOS Y NORMALIZADOS
            # ===================================================================
            if mutable_state:
                # Actualizar los datos parseados/normalizados en el estado mutable
                mutable_state.update(
                    zone=request_data["zone"],
                    service_name=request_data["service_name"],
                    target_date=str(request_data["target_date"]),
                    window_start=request_data["window_start"],
                    window_end=request_data["window_end"],
                )
                print(f"[search_available_slots] Estado mutable actualizado con fechas parseadas: {mutable_state.to_dict()}")

            result = generate_slots(
                db=db,
                zone_name=request_data["zone"],
                service_name=request_data["service_name"],
                target_date=request_data["target_date"],
                window_start=request_data["window_start"],
                window_end=request_data["window_end"],
            )

            # Guardar slots en mutable_state para que main.py los persista en ConversationState
            if mutable_state and hasattr(mutable_state, "set_slots"):
                mutable_state.set_slots(result.get("options", []))

            status = _classify_scheduler_result(result)

            return {
                "success": True,
                "status": status,
                "message": result.get("message"),
                "normalized_request": request_data,
                "options": result.get("options", []),
                "slot_count": len(result.get("options", [])),
                "available_services": result.get("available_services", []),
            }
        except Exception as e:
            return {
                "success": False,
                "status": "slot_search_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 6: VALIDACIÓN SIMPLE DE FECHA (COMPATIBILIDAD)
    # -------------------------------------------------------------------------
    @tool(args_schema=DateValidationInput)
    def validate_date(date_string: str) -> dict:
        """
        Tool liviana para compatibilidad. En realidad, el agente debería
        preferir validate_booking_request en lugar de llamar esta tool sola.
        """
        from datetime import date

        try:
            parsed = parse_date(date_string)
            if parsed < date.today():
                return {
                    "success": False,
                    "status": "past_date",
                    "message": "La fecha no puede estar en el pasado.",
                    "validated_date": parsed.isoformat(),
                }

            return {
                "success": True,
                "status": "valid_date",
                "message": "Fecha válida.",
                "validated_date": parsed.isoformat(),
            }
        except Exception as e:
            return {
                "success": False,
                "status": "invalid_date",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 7: IDENTIFICACIÓN DE CLIENTE POR RUT
    # -------------------------------------------------------------------------
    @tool(args_schema=RutInput)
    def lookup_client_by_rut(rut: str) -> dict:
        """
        Busca un cliente en la base de datos por su RUT.
        Úsala en el Paso 1 del flujo: cuando el usuario entrega su RUT.
        Si el cliente existe, retorna sus datos. Si no existe, indica que no
        se puede continuar.
        """
        try:
            normalized_rut = rut.strip()
            client = db.query(Client).filter(Client.rut == normalized_rut).first()

            if client is None:
                return {
                    "success": False,
                    "status": "client_not_found",
                    "message": f"No se encontró ningún cliente con el RUT {normalized_rut}.",
                    "rut": normalized_rut,
                }

            # Persistir datos del cliente en estado mutable
            if mutable_state is not None:
                mutable_state.update(
                    client_rut=normalized_rut,
                    client_verified=True,
                    client_id=client.id,
                    client_name=client.name,
                    client_contact=client.contact,
                    address=client.address,
                    zone=client.zone.name if client.zone else None,
                )

            return {
                "success": True,
                "status": "client_found",
                "message": "Cliente encontrado.",
                "client": {
                    "id": client.id,
                    "rut": client.rut,
                    "name": client.name,
                    "contact": client.contact,
                    "address": client.address,
                    "zone": client.zone.name if client.zone else None,
                },
            }
        except Exception as e:
            return {
                "success": False,
                "status": "lookup_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 8: LISTAR PRODUCTOS VINCULADOS AL CLIENTE
    # -------------------------------------------------------------------------
    @tool(args_schema=RutInput)
    def get_client_products(rut: str) -> dict:
        """
        Devuelve todos los productos vinculados al cliente identificado por RUT.
        Retorna descripción completa, tipo, marca, modelo y características de cada
        producto. Úsala en el Paso 2 para que puedas leer los productos y determinar
        por ti mismo si el producto que menciona el usuario está registrado.
        """
        try:
            normalized_rut = rut.strip()
            client = db.query(Client).filter(Client.rut == normalized_rut).first()

            if client is None:
                return {
                    "success": False,
                    "status": "client_not_found",
                    "message": f"No se encontró ningún cliente con el RUT {normalized_rut}.",
                }

            linked = (
                db.query(ClienteProducto)
                .filter(ClienteProducto.client_id == client.id)
                .all()
            )

            if not linked:
                return {
                    "success": False,
                    "status": "no_products_linked",
                    "message": "El cliente no tiene productos registrados.",
                }

            productos = []
            for link in linked:
                p = link.producto
                productos.append({
                    "id_producto": p.id_producto,
                    "tipo": p.tipo_producto.nombre_tipo if p.tipo_producto else None,
                    "marca": p.marca.nombre_marca if p.marca else None,
                    "modelo": p.modelo.nombre_modelo if p.modelo else None,
                    "sku": p.modelo.sku if p.modelo else None,
                    "descripcion": p.descripcion,
                    "caracteristicas_principales": p.caracteristicas_principales,
                })

            return {
                "success": True,
                "status": "products_listed",
                "message": f"El cliente tiene {len(productos)} producto(s) registrado(s).",
                "products": productos,
            }
        except Exception as e:
            return {
                "success": False,
                "status": "products_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 9: CONFIRMAR QUE UN PRODUCTO ESPECÍFICO ESTÁ VINCULADO AL CLIENTE
    # -------------------------------------------------------------------------
    @tool(args_schema=ProductQueryInput)
    def confirm_client_product(rut: str, product_query: str) -> dict:
        """
        Confirma formalmente que el producto descrito está vinculado al cliente.
        Úsala SOLO después de haber llamado get_client_products y haber determinado
        por ti mismo que el producto existe. Pasa en product_query la descripción más
        específica posible (tipo + marca + modelo). Registra el producto en el estado
        de la conversación para continuar el flujo.
        """
        try:
            normalized_rut = rut.strip()
            client = db.query(Client).filter(Client.rut == normalized_rut).first()

            if client is None:
                return {
                    "success": False,
                    "status": "client_not_found",
                    "message": f"No se encontró ningún cliente con el RUT {normalized_rut}.",
                }

            linked = (
                db.query(ClienteProducto)
                .filter(ClienteProducto.client_id == client.id)
                .all()
            )

            if not linked:
                return {
                    "success": False,
                    "status": "no_products_linked",
                    "message": "El cliente no tiene productos registrados.",
                }

            # Construir lista de productos con texto indexable
            productos = []
            for link in linked:
                p = link.producto
                # Indexar todos los campos relevantes para keyword search
                keywords = " ".join(filter(None, [
                    p.tipo_producto.nombre_tipo if p.tipo_producto else "",
                    p.marca.nombre_marca if p.marca else "",
                    p.modelo.nombre_modelo if p.modelo else "",
                    p.modelo.sku if p.modelo and p.modelo.sku else "",
                    p.descripcion or "",
                    p.caracteristicas_principales or "",
                ]))
                productos.append({
                    "id_producto": p.id_producto,
                    "tipo": p.tipo_producto.nombre_tipo if p.tipo_producto else None,
                    "marca": p.marca.nombre_marca if p.marca else None,
                    "modelo": p.modelo.nombre_modelo if p.modelo else None,
                    "sku": p.modelo.sku if p.modelo else None,
                    "descripcion": p.descripcion,
                    "caracteristicas": p.caracteristicas_principales,
                    "keywords": keywords,
                })

            # Keyword matching: dividir la query en palabras clave y contar coincidencias
            q_words = set(_normalize_text(product_query).split())
            scored = []
            for prod in productos:
                kw_norm = set(_normalize_text(prod["keywords"]).split())
                score = len(q_words & kw_norm)
                if score > 0:
                    scored.append((score, prod))

            scored.sort(key=lambda x: x[0], reverse=True)

            if scored:
                best_score, best = scored[0]
                product_data = {
                    "id_producto": best["id_producto"],
                    "tipo": best["tipo"],
                    "marca": best["marca"],
                    "modelo": best["modelo"],
                    "sku": best["sku"],
                    "descripcion": best["descripcion"],
                    "caracteristicas": best["caracteristicas"],
                }
                if mutable_state is not None:
                    mutable_state.update(identified_product=product_data)
                    print(f"[TOOL] confirm_client_product guardó producto: {product_data}")
                return {
                    "success": True,
                    "status": "product_confirmed",
                    "message": "Producto confirmado y vinculado al cliente.",
                    "product": product_data,
                    "match_score": best_score,
                }

            return {
                "success": False,
                "status": "product_not_linked",
                "message": "Ningún producto registrado para este cliente coincide con la descripción.",
                "rut": normalized_rut,
                "query": product_query,
            }
        except Exception as e:
            return {
                "success": False,
                "status": "product_confirm_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 10: REGISTRAR DESCRIPCIÓN DEL PROBLEMA
    # -------------------------------------------------------------------------
    @tool(args_schema=ProblemDescriptionInput)
    def set_problem_description(description: str) -> dict:
        """
        Registra la descripción del problema o falla que reporta el usuario sobre su producto.
        Úsala en el Paso 3, justo después de que el usuario describe qué le ocurre al producto
        (ej: "hace mucho ruido", "no enfría", "no centrifuga"). Invócala con la descripción
        textual tal como la expresó el usuario.
        """
        try:
            if mutable_state is not None:
                mutable_state.update(problem_description=description)
                print(f"[TOOL] set_problem_description guardó: {description}")
            return {
                "success": True,
                "status": "problem_recorded",
                "message": "Descripción del problema registrada correctamente.",
                "description": description,
            }
        except Exception as e:
            return {
                "success": False,
                "status": "problem_record_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 11: CREAR RESERVA EN LA BASE DE DATOS
    # -------------------------------------------------------------------------
    @tool(args_schema=BookVisitInput)
    def book_visit(technician_id: int, starts_at: str, ends_at: str) -> dict:
        """
        Crea la reserva definitiva en la base de datos.
        Úsala SOLO cuando el usuario haya confirmado explícitamente la opción de horario
        (ej: responde "sí", "confirmo", "dale", etc.).
        Requiere que client_id y service_id estén disponibles (cargados al verificar el
        cliente y al llamar search_available_slots). Pasa el technician_id, starts_at y
        ends_at EXACTAMENTE como los devolvió search_available_slots.
        """
        from app.services.scheduler import technician_has_conflict

        try:
            # ── Guardia de reagendado: si hay un reschedule en curso, rechazar book_visit ──
            reschedule_id = mutable_state.get("reschedule_visit_id") if mutable_state else None
            if reschedule_id:
                return {
                    "success": False,
                    "status": "reschedule_in_progress",
                    "message": (
                        f"Hay un reagendado en curso para la visita ID {reschedule_id}. "
                        "DEBES usar reschedule_visit, NO book_visit. "
                        "Llama reschedule_visit con el visit_id, technician_id, starts_at y ends_at del nuevo horario elegido."
                    ),
                }

            client_id = mutable_state.get("client_id") if mutable_state else None
            service_name = mutable_state.get("service_name") if mutable_state else None

            if not client_id:
                return {
                    "success": False,
                    "status": "missing_client",
                    "message": "No hay cliente verificado en el estado de la conversación.",
                }

            # Resolver service_id desde service_name
            service = db.query(Service).filter(Service.name.ilike(service_name or "")).first()
            if not service:
                return {
                    "success": False,
                    "status": "missing_service",
                    "message": f"No se pudo resolver el servicio '{service_name}'. Usa get_available_services para ver el catálogo.",
                }

            # ── Guardia anti-duplicado ────────────────────────────────────────
            # Si el cliente ya tiene una visita activa futura para este servicio,
            # rechazar la creación y pedir que use reschedule_visit.
            from datetime import datetime as _now_dt
            existing_active = (
                db.query(Visit)
                .filter(
                    Visit.client_id == client_id,
                    Visit.service_id == service.id,
                    Visit.status == "scheduled",
                    Visit.starts_at > _now_dt.utcnow(),
                )
                .first()
            )
            if existing_active:
                return {
                    "success": False,
                    "status": "duplicate_visit",
                    "message": (
                        f"El cliente ya tiene una visita activa para '{service.name}' "
                        f"el {existing_active.starts_at.strftime('%d/%m/%Y a las %H:%M')} "
                        f"(ID {existing_active.id}). "
                        "Si deseas cambiarla usa reschedule_visit. "
                        "Si es una nueva visita adicional, confirma explícitamente que así lo desea el cliente."
                    ),
                    "existing_visit_id": existing_active.id,
                    "existing_starts_at": existing_active.starts_at.isoformat(),
                }

            starts_dt = datetime.fromisoformat(starts_at)
            ends_dt = datetime.fromisoformat(ends_at)

            # Validar que el técnico existe en la BD
            from app.core.models import Technician as _TechModel
            tech_exists = db.query(_TechModel).filter(_TechModel.id == technician_id).first()
            if not tech_exists:
                return {
                    "success": False,
                    "status": "invalid_technician",
                    "message": (
                        f"El técnico con ID {technician_id} ya no existe en el sistema. "
                        "Los datos del horario están desactualizados. "
                        "Llama search_available_slots de nuevo para obtener opciones vigentes."
                    ),
                }

            if technician_has_conflict(db, technician_id, starts_dt, ends_dt):
                return {
                    "success": False,
                    "status": "slot_conflict",
                    "message": "El horario seleccionado ya no está disponible. Por favor busca otro horario.",
                }

            problem_description = mutable_state.get("problem_description") if mutable_state else None

            # Capturar valores escalares ANTES de los commits para evitar
            # el lazy-load post-expiración de los objetos ORM.
            service_id = service.id
            service_name_str = service.name

            visit = Visit(
                client_id=client_id,
                service_id=service_id,
                technician_id=technician_id,
                status="scheduled",
                starts_at=starts_dt,
                ends_at=ends_dt,
                observations=problem_description,
            )
            db.add(visit)
            db.commit()
            db.refresh(visit)
            visit_id_created = visit.id  # Capturar antes del segundo commit

            agenda_event = AgendaEvent(
                technician_id=technician_id,
                visit_id=visit_id_created,
                starts_at=starts_dt,
                ends_at=ends_dt,
                event_type="visit",
            )
            db.add(agenda_event)
            db.commit()

            # Persistir visit_id en mutable_state para que main.py lo devuelva al frontend
            if mutable_state is not None:
                mutable_state.update(visit_id=visit_id_created)

            # Sincronizar con Google Calendar (best-effort, no bloquea el booking)
            # Usamos una sesión separada para evitar interferir con la transacción principal.
            try:
                import traceback as _tb
                from app.services.calendar_service import create_visit_event
                from app.core.models import Technician as TechnicianModel, Client as ClientModel
                from app.core.database import SessionLocal

                cal_db = SessionLocal()
                try:
                    tech = cal_db.query(TechnicianModel).filter(TechnicianModel.id == technician_id).first()
                    cal_client = cal_db.query(ClientModel).filter(ClientModel.id == client_id).first()

                    print(f"[TOOL] book_visit: calendar sync — tech_id={technician_id} calendar_id={tech.google_calendar_id if tech else None} client_id={client_id}")
                    if tech and tech.google_calendar_id and cal_client:
                        event_id = create_visit_event(
                            technician_google_calendar_id=tech.google_calendar_id,
                            technician_name=tech.name,
                            client_name=cal_client.name,
                            client_address=cal_client.address,
                            service_name=service_name_str,
                            starts_at=starts_dt,
                            ends_at=ends_dt,
                            observations=problem_description,
                        )
                        if event_id:
                            cal_db.query(Visit).filter(Visit.id == visit_id_created).update(
                                {"google_calendar_event_id": event_id}
                            )
                            cal_db.commit()
                            print(f"[TOOL] book_visit: Google Calendar event_id={event_id} ✓")
                        else:
                            print(f"[TOOL] book_visit: create_visit_event retornó None — fallo silencioso en API de Google")
                    else:
                        print(f"[TOOL] book_visit: Calendar omitido — tech={tech}, cal_client={cal_client}, calendar_id={tech.google_calendar_id if tech else None}")
                except Exception as cal_inner:
                    cal_db.rollback()
                    print(f"[TOOL] book_visit: Google Calendar sync falló (no crítico): {cal_inner}")
                    _tb.print_exc()
                finally:
                    cal_db.close()
            except Exception as cal_exc:
                print(f"[TOOL] book_visit: Google Calendar sync error inesperado: {cal_exc}")

            print(f"[TOOL] book_visit creó visita id={visit_id_created} para client_id={client_id}")
            return {
                "success": True,
                "status": "booked",
                "message": "Visita agendada correctamente.",
                "visit_id": visit_id_created,
                "client_id": client_id,
                "service": service_name_str,
                "technician_id": technician_id,
                "starts_at": starts_at,
                "ends_at": ends_at,
            }
        except Exception as e:
            import traceback as _tb_book
            print(f"[TOOL] book_visit EXCEPTION: {type(e).__name__}: {e}")
            _tb_book.print_exc()
            db.rollback()
            # Detectar violación de constraint única (turno ya ocupado o visita duplicada)
            err_str = str(e)
            if "UniqueViolation" in err_str or "uq_visit_client_tech_start" in err_str or "llave duplicada" in err_str or "duplicate key" in err_str:
                return {
                    "success": False,
                    "status": "duplicate_slot",
                    "message": (
                        "Este horario ya está ocupado para ese técnico o cliente. "
                        "Por favor busca otro horario con search_available_slots. "
                        "Si intentabas reagendar una visita existente usa reschedule_visit, NO book_visit."
                    ),
                }
            return {
                "success": False,
                "status": "booking_error",
                "message": err_str,
            }

    # -------------------------------------------------------------------------
    # TOOL 12: LISTAR VISITAS AGENDADAS DEL CLIENTE
    # -------------------------------------------------------------------------
    @tool(args_schema=RutInput)
    def get_client_visits(rut: str) -> dict:
        """
        Devuelve las visitas agendadas (no canceladas) del cliente identificado por RUT.
        Úsala cuando el usuario quiera reagendar o cancelar una visita, para mostrarle
        qué visitas tiene activas y cuál desea modificar.
        """
        try:
            normalized_rut = rut.strip()
            client = db.query(Client).filter(Client.rut == normalized_rut).first()

            if client is None:
                return {
                    "success": False,
                    "status": "client_not_found",
                    "message": f"No se encontró ningún cliente con el RUT {normalized_rut}.",
                }

            from datetime import datetime as _dt
            now = _dt.utcnow()
            visits = (
                db.query(Visit)
                .filter(
                    Visit.client_id == client.id,
                    Visit.status == "scheduled",
                    Visit.starts_at > now,
                )
                .order_by(Visit.starts_at.asc())
                .all()
            )

            if not visits:
                return {
                    "success": False,
                    "status": "no_visits",
                    "message": "El cliente no tiene visitas agendadas activas.",
                }

            from app.core.models import Service as ServiceModel, Technician as TechnicianModel
            result = []
            for v in visits:
                svc = db.query(ServiceModel).filter(ServiceModel.id == v.service_id).first()
                tech = db.query(TechnicianModel).filter(TechnicianModel.id == v.technician_id).first()
                result.append({
                    "visit_id": v.id,
                    "status": v.status,
                    "service": svc.name if svc else None,
                    "technician": tech.name if tech else None,
                    "starts_at": v.starts_at.isoformat(),
                    "ends_at": v.ends_at.isoformat(),
                    "observations": v.observations,
                })

            return {
                "success": True,
                "status": "visits_listed",
                "message": f"El cliente tiene {len(result)} visita(s) agendada(s).",
                "visits": result,
            }
        except Exception as e:
            return {
                "success": False,
                "status": "visits_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 13: REAGENDAR VISITA (CAMBIO DE DÍA/HORARIO)
    # -------------------------------------------------------------------------
    @tool(args_schema=RescheduleVisitInput)
    def reschedule_visit(visit_id: int, technician_id: int, starts_at: str, ends_at: str) -> dict:
        """
        Reagenda una visita existente a un nuevo día y horario.
        Úsala SOLO después de:
          1. Llamar get_client_visits para obtener el visit_id correcto.
          2. Llamar set_reschedule_visit_id para guardar el visit_id elegido.
          3. Llamar search_available_slots con la nueva fecha para obtener las opciones.
          4. El usuario haya confirmado el nuevo horario.
        Pasa technician_id, starts_at y ends_at EXACTAMENTE como los devolvió search_available_slots.
        El parámetro visit_id debe ser el ID numérico real de la visita (NO el índice de la opción de horario).
        """
        from app.services.scheduler import technician_has_conflict

        try:
            client_id = mutable_state.get("client_id") if mutable_state else None

            # Fallback: si el agente pasó 0 o un valor incorrecto, leer del estado guardado
            saved_id = mutable_state.get("reschedule_visit_id") if mutable_state else None
            if not visit_id and saved_id:
                visit_id = saved_id
                print(f"[TOOL] reschedule_visit: usando reschedule_visit_id del estado = {visit_id}")

            visit = db.query(Visit).filter(Visit.id == visit_id).first()

            if visit is None:
                # Dar contexto útil al agente para que corrija
                hint = f" El visit_id guardado en estado es: {saved_id}." if saved_id else ""
                return {
                    "success": False,
                    "status": "visit_not_found",
                    "message": f"No se encontró la visita con ID {visit_id}.{hint} Usa get_client_visits para obtener el ID correcto y luego set_reschedule_visit_id para guardarlo.",
                }

            if not client_id:
                return {
                    "success": False,
                    "status": "client_not_verified",
                    "message": "El cliente debe estar verificado antes de reagendar. Llama lookup_client_by_rut primero.",
                }

            if visit.client_id != client_id:
                return {
                    "success": False,
                    "status": "visit_not_owned",
                    "message": "La visita no pertenece al cliente verificado.",
                }

            if visit.status == "cancelled":
                return {
                    "success": False,
                    "status": "visit_cancelled",
                    "message": "No se puede reagendar una visita que ya está cancelada.",
                }

            new_starts = datetime.fromisoformat(starts_at)
            new_ends = datetime.fromisoformat(ends_at)

            # Verificar conflicto en el nuevo horario, excluyendo la visita actual
            # (si el técnico es el mismo no queremos que colisione consigo misma)
            existing_events = (
                db.query(AgendaEvent)
                .filter(
                    AgendaEvent.technician_id == technician_id,
                    AgendaEvent.visit_id != visit_id,
                    AgendaEvent.starts_at < new_ends,
                    AgendaEvent.ends_at > new_starts,
                )
                .first()
            )
            if existing_events:
                return {
                    "success": False,
                    "status": "slot_conflict",
                    "message": "El nuevo horario ya no está disponible. Por favor busca otro horario.",
                }

            old_starts = visit.starts_at
            old_ends = visit.ends_at
            old_technician_id = visit.technician_id
            old_calendar_event_id = visit.google_calendar_event_id
            # Capturar valores escalares antes de los commits
            visit_client_id = visit.client_id
            visit_service_id = visit.service_id
            visit_observations = visit.observations

            # Actualizar la visita
            visit.technician_id = technician_id
            visit.starts_at = new_starts
            visit.ends_at = new_ends
            db.flush()

            # Actualizar o reemplazar el AgendaEvent correspondiente
            agenda_event = (
                db.query(AgendaEvent)
                .filter(AgendaEvent.visit_id == visit_id)
                .first()
            )
            if agenda_event:
                agenda_event.technician_id = technician_id
                agenda_event.starts_at = new_starts
                agenda_event.ends_at = new_ends
            else:
                agenda_event = AgendaEvent(
                    technician_id=technician_id,
                    visit_id=visit_id,
                    starts_at=new_starts,
                    ends_at=new_ends,
                    event_type="visit",
                )
                db.add(agenda_event)

            db.commit()
            db.refresh(visit)

            # Sincronizar con Google Calendar (best-effort)
            try:
                import traceback as _tb
                from app.services.calendar_service import create_visit_event, delete_visit_event
                from app.core.models import Technician as TechnicianModel, Client as ClientModel, Service as ServiceModel
                from app.core.database import SessionLocal

                cal_db = SessionLocal()
                try:
                    tech = cal_db.query(TechnicianModel).filter(TechnicianModel.id == technician_id).first()
                    cal_client = cal_db.query(ClientModel).filter(ClientModel.id == visit_client_id).first()
                    svc = cal_db.query(ServiceModel).filter(ServiceModel.id == visit_service_id).first()

                    # Eliminar evento anterior si existe
                    if old_calendar_event_id and old_technician_id:
                        old_tech = cal_db.query(TechnicianModel).filter(TechnicianModel.id == old_technician_id).first()
                        if old_tech and old_tech.google_calendar_id:
                            delete_visit_event(old_tech.google_calendar_id, old_calendar_event_id)

                    # Crear nuevo evento
                    if tech and tech.google_calendar_id and cal_client and svc:
                        new_event_id = create_visit_event(
                            technician_google_calendar_id=tech.google_calendar_id,
                            technician_name=tech.name,
                            client_name=cal_client.name,
                            client_address=cal_client.address,
                            service_name=svc.name,
                            starts_at=new_starts,
                            ends_at=new_ends,
                            observations=visit_observations,
                        )
                        if new_event_id:
                            cal_db.query(Visit).filter(Visit.id == visit_id).update(
                                {"google_calendar_event_id": new_event_id}
                            )
                            cal_db.commit()
                            print(f"[TOOL] reschedule_visit: Google Calendar event_id={new_event_id}")
                    else:
                        print(f"[TOOL] reschedule_visit: Calendar omitido — tech={tech}, client={cal_client}, svc={svc}")
                except Exception as cal_inner:
                    cal_db.rollback()
                    print(f"[TOOL] reschedule_visit: Google Calendar sync falló (no crítico): {cal_inner}")
                    _tb.print_exc()
                finally:
                    cal_db.close()
            except Exception as cal_exc:
                print(f"[TOOL] reschedule_visit: Google Calendar sync error inesperado: {cal_exc}")

            # Limpiar reschedule_visit_id — el flujo de reagendado concluyó
            if mutable_state:
                mutable_state.update(reschedule_visit_id=None)
            print(f"[TOOL] reschedule_visit: visita id={visit_id} reagendada a {starts_at}")
            return {
                "success": True,
                "status": "rescheduled",
                "message": "Visita reagendada correctamente.",
                "visit_id": visit_id,
                "previous_starts_at": old_starts.isoformat(),
                "previous_ends_at": old_ends.isoformat(),
                "new_starts_at": starts_at,
                "new_ends_at": ends_at,
                "technician_id": technician_id,
            }
        except Exception as e:
            db.rollback()
            # Limpiar reschedule_visit_id para que el flujo no quede bloqueado
            if mutable_state:
                mutable_state.update(reschedule_visit_id=None)
            return {
                "success": False,
                "status": "reschedule_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 14: CANCELAR VISITA
    # -------------------------------------------------------------------------
    @tool(args_schema=VisitIdInput)
    def cancel_visit(visit_id: int) -> dict:
        """
        Cancela una visita agendada.
        Úsala SOLO después de:
          1. Llamar get_client_visits para confirmar el visit_id.
          2. El usuario haya confirmado que desea cancelar.
        Marca la visita como cancelada, elimina el evento de agenda y lo borra
        de Google Calendar si aplica.
        """
        try:
            client_id = mutable_state.get("client_id") if mutable_state else None

            visit = db.query(Visit).filter(Visit.id == visit_id).first()

            if visit is None:
                return {
                    "success": False,
                    "status": "visit_not_found",
                    "message": f"No se encontró la visita con ID {visit_id}.",
                }

            if not client_id:
                return {
                    "success": False,
                    "status": "client_not_verified",
                    "message": "El cliente debe estar verificado antes de cancelar. Llama lookup_client_by_rut primero.",
                }

            if visit.client_id != client_id:
                return {
                    "success": False,
                    "status": "visit_not_owned",
                    "message": "La visita no pertenece al cliente verificado.",
                }

            if visit.status == "cancelled":
                return {
                    "success": False,
                    "status": "already_cancelled",
                    "message": "La visita ya está cancelada.",
                }

            old_technician_id = visit.technician_id
            old_calendar_event_id = visit.google_calendar_event_id

            # Actualizar estado de la visita
            visit.status = "cancelled"
            db.flush()

            # Eliminar AgendaEvents asociados
            db.query(AgendaEvent).filter(AgendaEvent.visit_id == visit_id).delete()

            db.commit()

            # Eliminar evento de Google Calendar (best-effort)
            try:
                if old_calendar_event_id and old_technician_id:
                    import traceback as _tb
                    from app.services.calendar_service import delete_visit_event
                    from app.core.models import Technician as TechnicianModel
                    from app.core.database import SessionLocal

                    cal_db = SessionLocal()
                    try:
                        tech = cal_db.query(TechnicianModel).filter(
                            TechnicianModel.id == old_technician_id
                        ).first()
                        if tech and tech.google_calendar_id:
                            delete_visit_event(tech.google_calendar_id, old_calendar_event_id)
                            print(f"[TOOL] cancel_visit: evento de Calendar eliminado")
                    except Exception as cal_inner:
                        cal_db.rollback()
                        print(f"[TOOL] cancel_visit: Google Calendar sync falló (no crítico): {cal_inner}")
                        _tb.print_exc()
                    finally:
                        cal_db.close()
            except Exception as cal_exc:
                print(f"[TOOL] cancel_visit: Google Calendar sync error inesperado: {cal_exc}")

            print(f"[TOOL] cancel_visit: visita id={visit_id} cancelada")
            return {
                "success": True,
                "status": "cancelled",
                "message": "Visita cancelada correctamente.",
                "visit_id": visit_id,
            }
        except Exception as e:
            db.rollback()
            return {
                "success": False,
                "status": "cancel_error",
                "message": str(e),
            }

    # -------------------------------------------------------------------------
    # TOOL 15: GUARDAR VISIT_ID PARA REAGENDADO
    # -------------------------------------------------------------------------
    @tool(args_schema=SetRescheduleVisitInput)
    def set_reschedule_visit_id(visit_id: int) -> dict:
        """
        Guarda el ID de la visita que el usuario desea reagendar.
        Llámala INMEDIATAMENTE después de que el usuario confirme qué visita quiere
        reagendar (antes de buscar nuevos horarios). Esto asegura que reschedule_visit
        use el ID correcto y no lo confunda con el índice de un slot.
        """
        try:
            visit = db.query(Visit).filter(Visit.id == visit_id).first()
            if visit is None:
                return {
                    "success": False,
                    "status": "visit_not_found",
                    "message": f"No existe la visita con ID {visit_id}. Revisa el resultado de get_client_visits.",
                }
            if mutable_state is not None:
                mutable_state.update(reschedule_visit_id=visit_id)
                print(f"[TOOL] set_reschedule_visit_id guardó visit_id={visit_id}")
            return {
                "success": True,
                "status": "reschedule_visit_id_saved",
                "message": f"Visita {visit_id} seleccionada para reagendar.",
                "visit_id": visit_id,
                "starts_at": visit.starts_at.isoformat(),
                "ends_at": visit.ends_at.isoformat(),
            }
        except Exception as e:
            return {
                "success": False,
                "status": "error",
                "message": str(e),
            }

    return [
        lookup_client_by_rut,
        get_client_products,
        confirm_client_product,
        set_problem_description,
        extract_booking_context,
        detect_zone_in_message,
        get_available_services,
        search_zones,
        search_available_slots,
        book_visit,
        get_client_visits,
        set_reschedule_visit_id,
        reschedule_visit,
        cancel_visit,
    ]