"""
ENDPOINT DE CHAT - AGENTE CON TOOL CALLING

El agente conversacional maneja toda la interacción:
extrae datos del usuario, consulta disponibilidad y agenda visitas
mediante herramientas especializadas (Gemini + LangGraph ReAct).
"""

import secrets
import os as _os

# Requerido por oauthlib para permitir http:// en desarrollo local.
# Se carga ANTES de cualquier import de google_auth_oauthlib para que surta efecto.
_os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")

from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, RedirectResponse
from sqlalchemy.orm import Session
import traceback
import json

from app.core.database import Base, engine, get_db
from app.schemas.availability import AvailabilityRequest, AvailabilityResponse
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.scheduler import generate_slots
from app.ai.ai_agent import process_message_with_agent, stream_message_with_agent
from app.services.conversation_state import ConversationState
from app.services.conversation_manager import ConversationManager

import re as _re
import asyncio as _asyncio

from app.utils.time_parser import extract_hhmm as _extract_hhmm, extract_date_str as _extract_date


# =========================================================================
# CLASE DE ESTADO MUTABLE PARA EL AGENTE
# =========================================================================
class MutableExtractedData:
    """
    Estado mutable que las tools del agente pueden actualizar directamente.
    Esto permite que el agente "ingrese lo extraído" en tiempo real.
    """
    def __init__(self, initial_data: dict = None):
        self.data = initial_data or {
            "client_rut": None,
            "client_verified": False,
            "client_id": None,
            "client_name": None,
            "client_contact": None,
            "address": None,
            "zone": None,
            "problem_description": None,
            "identified_product": None,
            "service_name": None,
            "target_date": None,
            "window_start": None,
            "window_end": None,
            "visit_id": None,
            "reschedule_visit_id": None,
        }
        self.offered_slots: list = []
    
    def update(self, **kwargs):
        """Actualiza campos específicos"""
        # reschedule_visit_id puede ser explícitamente limpiado a None
        CLEARABLE_FIELDS = {"reschedule_visit_id"}
        for key, value in kwargs.items():
            if key not in self.data:
                continue
            if value is None and key not in CLEARABLE_FIELDS:
                continue
            # client_verified is a bool — allow False
            # Normalizar window_start / window_end → siempre "HH:MM"
            if key in ("window_start", "window_end"):
                value = _extract_hhmm(str(value))
                if value is None:
                    print(f"[MUTABLE STATE] Ignorado {key}: formato no reconocido")
                    continue
            # Normalizar target_date → siempre "YYYY-MM-DD"
            if key == "target_date":
                value = _extract_date(value)  # _extract_date = extract_date_str de time_parser
                if value is None:
                    print(f"[MUTABLE STATE] Ignorado target_date: formato no reconocido")
                    continue
            self.data[key] = value
            print(f"[MUTABLE STATE] Updated {key} = {value}")

    def set_data(self, data: dict):
        """Actualiza múltiples campos desde un diccionario"""
        for key, value in data.items():
            if key in self.data and value is not None:
                self.data[key] = value
        print(f"[MUTABLE STATE] set_data: {list(data.keys())}")

    def set_slots(self, slots: list):
        """Persiste los slots encontrados por el agente"""
        self.offered_slots = slots or []
        print(f"[MUTABLE STATE] Slots guardados: {len(self.offered_slots)}")

    def get(self, key: str):
        """Obtiene un campo específico"""
        return self.data.get(key)
    
    def to_dict(self) -> dict:
        """Convierte a diccionario para respuesta"""
        return self.data.copy()
    
    def has_data(self) -> bool:
        """Verifica si tiene algún dato"""
        return any(value is not None for value in self.data.values())

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Prototype MVP - Scheduler + AI")

# CORS para frontend React local en demo
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

conversation_manager = ConversationManager()

# almacenamiento simple en memoria para sesiones
conversation_store: dict[str, ConversationState] = {}
chat_history_store: dict[str, list[tuple[str, str]]] = {}
# Lock por session_id: evita condición de carrera si el mismo cliente abre
# dos requests concurrentes al endpoint de streaming.
_session_locks: dict[str, _asyncio.Lock] = {}


def _get_session_lock(session_id: str) -> _asyncio.Lock:
    if session_id not in _session_locks:
        _session_locks[session_id] = _asyncio.Lock()
    return _session_locks[session_id]


def state_to_extracted_data(state: ConversationState) -> dict:
    """
    Convierte el estado conversacional a un diccionario de datos extraídos.
    Esto asegura que siempre devolvamos los datos que están actualmente en el estado.
    """
    return {
        "client_rut": state.client_rut,
        "client_verified": state.client_verified,
        "client_id": state.client_id,
        "client_name": state.client_name,
        "client_contact": state.client_contact,
        "address": state.address,
        "zone": state.zone,
        "problem_description": state.problem_description,
        "identified_product": state.identified_product,
        "service_name": state.service_name,
        "target_date": state.target_date,
        "window_start": state.window_start,
        "window_end": state.window_end,
        "missing_fields": state.missing_fields,
    }



# =========================================================================
# OAUTH2 — Google Calendar
# =========================================================================

# CSRF + PKCE: almacena el Flow completo por state para reutilizar el code_verifier
_oauth_flow_store: dict[str, object] = {}


@app.get("/auth/google", summary="Inicia el flujo OAuth2 con Google Calendar")
def auth_google():
    """
    Redirige al consent screen de Google para autorizar acceso a Google Calendar.
    Tras autorizar, Google llama a /auth/google/callback con el código de autorización.
    """
    from app.core.oauth2 import build_flow
    try:
        flow = build_flow()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    state = secrets.token_urlsafe(32)

    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        state=state,
        prompt="consent",
    )

    # Guardar el flow completo para reutilizar el code_verifier en el callback
    _oauth_flow_store[state] = flow

    return RedirectResponse(url=auth_url)


@app.get("/auth/google/callback", summary="Callback OAuth2 de Google")
def auth_google_callback(
    request: Request,
    code: str = Query(..., description="Código de autorización de Google"),
    state: str = Query(..., description="Estado anti-CSRF"),
):
    """
    Google redirige aquí tras el consent screen.
    Intercambia el código por tokens y los persiste en token.json.
    """
    flow = _oauth_flow_store.pop(state, None)
    if flow is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Estado OAuth2 inválido o expirado. "
                "El servidor puede haberse reiniciado. Inicia el flujo de nuevo en /auth/google."
            ),
        )

    from app.core.oauth2 import save_credentials
    try:
        authorization_response = str(request.url)
        flow.fetch_token(authorization_response=authorization_response)
        save_credentials(flow.credentials)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Error al obtener token: {exc}")

    return {"message": "Autorización completada. Google Calendar conectado correctamente."}


@app.get("/auth/status", summary="Estado de la autorización OAuth2")
def auth_status():
    """Indica si existe un token OAuth2 válido para Google Calendar."""
    from app.core.oauth2 import is_authorized
    authorized = is_authorized()
    return {
        "authorized": authorized,
        "message": (
            "Google Calendar autorizado y listo."
            if authorized
            else "No autorizado. Visita GET /auth/google para conectar Google Calendar."
        ),
    }


@app.get("/")
def root():
    return {"message": "API del MVP funcionando"}


@app.post("/availability", response_model=AvailabilityResponse)
def check_availability(payload: AvailabilityRequest, db: Session = Depends(get_db)):
    try:
        result = generate_slots(
            db=db,
            zone_name=payload.zone,
            service_name=payload.service_name,
            target_date=payload.target_date,
            window_start=payload.window_start,
            window_end=payload.window_end,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    """
    Endpoint de chat con el agente conversacional (Tool Calling).
    El agente maneja toda la conversación: extrae datos, consulta disponibilidad
    y agenda visitas mediante herramientas especializadas.
    """
    async with _get_session_lock(payload.session_id):
        return await _chat_inner(payload, db)


async def _chat_inner(payload: ChatRequest, db: Session):
    # =========================================================================
    # INIT: Cargar o crear estado de conversación
    # =========================================================================
    state = conversation_store.get(payload.session_id)
    if state is None:
        state = conversation_manager.get_or_create_state(session_id=payload.session_id)

    # =========================================================================
    # INTERCEPCIÓN: selección de opción entre slots ofrecidos
    # =========================================================================
    if state.offered_options:
        user_action = conversation_manager.infer_user_action(state, payload.message)

        if user_action.action == "select_option":
            idx = user_action.payload.get("index")
            if idx is not None and state.select_option(idx):
                state.step = "awaiting_slot_confirmation"
                confirmation_text = conversation_manager.build_confirmation_summary(state)
                state.last_agent_message = confirmation_text
                conversation_store[payload.session_id] = state
                return {
                    "session_id": payload.session_id,
                    "intent": state.intent,
                    "step": state.step,
                    "extracted_data": state_to_extracted_data(state),
                    "response_text": confirmation_text,
                    "options": [o.model_dump() for o in state.offered_options],
                    "available_services": state.available_services,
                    "selected_option_index": state.selected_option_index,
                    "visit_id": None,
                }

    # =========================================================================
    # INTERCEPCIÓN: confirmación de reserva
    # =========================================================================
    if state.step == "awaiting_slot_confirmation" and state.offered_options:
        try:
            confirmation_result = conversation_manager.handle_booking_confirmation(
                db=db, state=state, user_message=payload.message
            )
        except HTTPException as e:
            if e.status_code == 409:
                # El slot fue tomado por otro usuario entre la selección y la confirmación.
                # Resetear la selección y pedir al usuario que elija otra opción.
                state.selected_option_index = None
                state.step = "showing_options"
                conversation_store[payload.session_id] = state
                response_text = (
                    "Lo sentimos, ese horario acaba de ser tomado por otro cliente. "
                    "Por favor elige otra de las opciones disponibles."
                )
                return {
                    "session_id": payload.session_id,
                    "intent": state.intent,
                    "step": state.step,
                    "extracted_data": state_to_extracted_data(state),
                    "response_text": response_text,
                    "options": [o.model_dump() for o in state.offered_options],
                    "available_services": state.available_services,
                    "selected_option_index": state.selected_option_index,
                    "visit_id": None,
                }
            raise
        state = confirmation_result["state"]
        conversation_store[payload.session_id] = state
        visit = confirmation_result.get("visit")
        return {
            "session_id": payload.session_id,
            "intent": state.intent,
            "step": state.step,
            "extracted_data": state_to_extracted_data(state),
            "response_text": confirmation_result["response_text"],
            "options": [o.model_dump() for o in state.offered_options],
            "available_services": state.available_services,
            "selected_option_index": state.selected_option_index,
            "visit_id": visit.id if visit else None,
        }

    # =========================================================================
    # AGENTE (Tool Calling)
    # =========================================================================
    try:
        print(f"[AGENTE] Procesando: {payload.message}")
        print(f"[ESTADO] client={state.client_name}, product={state.identified_product}, problem={state.problem_description}, zone={state.zone}")

        _product_info = ""
        if state.identified_product:
            p = state.identified_product
            _product_info = f"{p.get('tipo', '')} {p.get('marca', '')} {p.get('modelo', '')}".strip() or "(identificado)"

        if state.reschedule_visit_id:
            instruccion_6 = f"6. FLUJO DE REAGENDADO ACTIVO — visita ID {state.reschedule_visit_id} ya seleccionada. Continúa el flujo de reagendado del system prompt. No llames book_visit."
        else:
            instruccion_6 = "6. Detecta la intención del usuario y sigue el flujo correspondiente del system prompt. Si es nueva visita y tienes zona, fecha, horario y servicio, invoca search_available_slots."

        estado_previo_texto = f"""
DATOS YA CAPTURADOS EN CONVERSACIÓN ANTERIOR:
- RUT cliente: {state.client_rut or '(no capturado)'}
- Cliente verificado: {'Sí' if state.client_verified else 'No'}
- Nombre del cliente: {state.client_name or '(no capturado)'}
- Contacto del cliente: {state.client_contact or '(no capturado)'}
- Dirección: {state.address or '(no capturado)'}
- Zona/Comuna: {state.zone or '(no capturado)'}
- Producto identificado: {_product_info or '(no identificado)'}
- Descripción del problema: {state.problem_description or '(no capturado)'}
- Fecha: {state.target_date or '(no capturado)'}
- Horario: {state.window_start}-{state.window_end if state.window_start and state.window_end else '(no capturado)'}

Nuevo mensaje del usuario: {payload.message}

Instrucciones:
1. Extrae TODOS los nuevos datos del mensaje actual.
2. Recuerda y mantén los datos ya capturados (NO vuelvas a pedir lo que ya se tiene, incluido el RUT).
3. Si el RUT ya está verificado, NO vuelvas a pedirlo ni a ejecutar lookup_client_by_rut.
4. Si el producto ya está identificado, NO vuelvas a identificarlo.
5. Si falta información, pide SOLO lo que falta.
{instruccion_6}
"""

        mutable_state = MutableExtractedData({
            "client_rut": state.client_rut,
            "client_verified": state.client_verified,
            "client_id": state.client_id,
            "client_name": state.client_name,
            "client_contact": state.client_contact,
            "address": state.address,
            "zone": state.zone,
            "problem_description": state.problem_description,
            "identified_product": state.identified_product,
            "service_name": state.service_name,
            "target_date": state.target_date,
            "window_start": state.window_start,
            "window_end": state.window_end,
            "reschedule_visit_id": state.reschedule_visit_id,
        })
        print(f"[MUTABLE STATE] Inicializado: {mutable_state.to_dict()}")

        session_history = chat_history_store.get(payload.session_id, [])

        print("[AGENT] Iniciando tool calling agent...")
        agent_result = process_message_with_agent(
            user_message=estado_previo_texto,
            chat_history=session_history,
            db=db,
            extracted_data=None,
            mutable_state=mutable_state,
        )
        print(f"[AGENT] Resultado: success={agent_result.get('success')}")
        print(f"[MUTABLE STATE] Después del agente: {mutable_state.to_dict()}")

        if not agent_result.get("success"):
            error_msg = agent_result.get("error", "Error desconocido del agente")
            raise HTTPException(status_code=500, detail=f"El agente no pudo procesar el mensaje: {error_msg}")

        extracted_data_final = mutable_state.to_dict()
        print(f"[FINAL EXTRACTED DATA] {extracted_data_final}")

        # Persist chat turn so the agent remembers previous exchanges
        turn_history = chat_history_store.get(payload.session_id, [])
        turn_history.append((estado_previo_texto, agent_result["response"]))
        chat_history_store[payload.session_id] = turn_history

        state.client_rut = extracted_data_final.get("client_rut") or state.client_rut
        state.client_verified = extracted_data_final.get("client_verified") or state.client_verified
        state.client_id = extracted_data_final.get("client_id") or state.client_id
        state.client_name = extracted_data_final.get("client_name") or state.client_name
        state.client_contact = extracted_data_final.get("client_contact") or state.client_contact
        state.address = extracted_data_final.get("address") or state.address
        state.zone = extracted_data_final.get("zone") or state.zone
        state.problem_description = extracted_data_final.get("problem_description") or state.problem_description
        state.identified_product = extracted_data_final.get("identified_product") or state.identified_product
        state.service_name = extracted_data_final.get("service_name") or state.service_name
        state.target_date = extracted_data_final.get("target_date") or state.target_date
        state.window_start = extracted_data_final.get("window_start") or state.window_start
        state.window_end = extracted_data_final.get("window_end") or state.window_end
        # Sync directo desde el agente: None significa que el reagendado concluyó
        state.reschedule_visit_id = extracted_data_final.get("reschedule_visit_id")
        state.intent = "schedule"
        state.refresh_missing_fields()

        if mutable_state.offered_slots:
            state.set_offered_options(mutable_state.offered_slots)
            state.step = "showing_options"
            print(f"[AGENT] Slots persistidos en state: {len(state.offered_options)} opciones")

        conversation_store[payload.session_id] = state

        return {
            "session_id": payload.session_id,
            "intent": "schedule",
            "step": state.step,
            "extracted_data": extracted_data_final,
            "response_text": agent_result["response"],
            "options": [o.model_dump() for o in state.offered_options],
            "available_services": agent_result.get("available_services", []),
            "selected_option_index": state.selected_option_index,
            "visit_id": extracted_data_final.get("visit_id"),
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"[AGENTE ERROR] {type(e).__name__}: {str(e)}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error del agente: {str(e)}")


# =========================================================================
# ENDPOINT DE CHAT CON STREAMING (SSE)
# =========================================================================
@app.post("/chat/stream")
async def chat_stream(payload: ChatRequest, db: Session = Depends(get_db)):
    """
    Endpoint de chat con Server-Sent Events (SSE).
    Transmite fragmentos de texto en tiempo real mientras el LLM genera la respuesta.
    Al finalizar envía un evento 'done' con los metadatos completos (opciones, estado, etc).
    """
    # Garantizar que dos requests concurrentes del mismo session_id no lean/escriban
    # el estado de sesión al mismo tiempo.
    async with _get_session_lock(payload.session_id):
        return await _chat_stream_inner(payload, db)


async def _chat_stream_inner(payload: ChatRequest, db: Session):
    # ── Flujos que no necesitan streaming (rápidos, sin LLM) ───────────────
    state = conversation_store.get(payload.session_id)
    if state is None:
        state = conversation_manager.get_or_create_state(session_id=payload.session_id)

    # Selección de opción entre slots ofrecidos
    if state.offered_options:
        user_action = conversation_manager.infer_user_action(state, payload.message)
        if user_action.action == "select_option":
            idx = user_action.payload.get("index")
            if idx is not None and state.select_option(idx):
                state.step = "awaiting_slot_confirmation"
                confirmation_text = conversation_manager.build_confirmation_summary(state)
                state.last_agent_message = confirmation_text
                conversation_store[payload.session_id] = state

                async def _quick_response():
                    yield f"data: {json.dumps({'text': confirmation_text})}\n\n"
                    yield f"data: {json.dumps({'done': True, 'options': [o.model_dump() for o in state.offered_options], 'step': state.step, 'session_id': payload.session_id})}\n\n"

                return StreamingResponse(_quick_response(), media_type="text/event-stream")

    # Confirmación de reserva
    if state.step == "awaiting_slot_confirmation" and state.offered_options:
        try:
            confirmation_result = conversation_manager.handle_booking_confirmation(
                db=db, state=state, user_message=payload.message
            )
        except HTTPException as e:
            if e.status_code == 409:
                # El slot fue tomado entre la selección y la confirmación.
                state.selected_option_index = None
                state.step = "showing_options"
                conversation_store[payload.session_id] = state
                slot_conflict_text = (
                    "Lo sentimos, ese horario acaba de ser tomado por otro cliente. "
                    "Por favor elige otra de las opciones disponibles."
                )

                async def _conflict_response():
                    yield f"data: {json.dumps({'text': slot_conflict_text})}\n\n"
                    yield f"data: {json.dumps({'done': True, 'options': [o.model_dump() for o in state.offered_options], 'step': state.step, 'session_id': payload.session_id, 'visit_id': None})}\n\n"

                return StreamingResponse(_conflict_response(), media_type="text/event-stream")
            raise
        state = confirmation_result["state"]
        conversation_store[payload.session_id] = state
        visit = confirmation_result.get("visit")
        response_text = confirmation_result["response_text"]

        async def _booking_response():
            yield f"data: {json.dumps({'text': response_text})}\n\n"
            yield f"data: {json.dumps({'done': True, 'options': [o.model_dump() for o in state.offered_options], 'step': state.step, 'session_id': payload.session_id, 'visit_id': visit.id if visit else None})}\n\n"

        return StreamingResponse(_booking_response(), media_type="text/event-stream")

    # ── Flujo del agente LLM (streaming real) ──────────────────────────────

    _product_info = ""
    if state.identified_product:
        p = state.identified_product
        _product_info = f"{p.get('tipo', '')} {p.get('marca', '')} {p.get('modelo', '')}".strip() or "(identificado)"

    if state.reschedule_visit_id:
        instruccion_6 = f"6. FLUJO DE REAGENDADO ACTIVO — visita ID {state.reschedule_visit_id} ya seleccionada. Continúa el flujo de reagendado del system prompt. No llames book_visit."
    else:
        instruccion_6 = "6. Detecta la intención del usuario y sigue el flujo correspondiente del system prompt. Si es nueva visita y tienes zona, fecha, horario y servicio, invoca search_available_slots."

    estado_previo_texto = f"""
DATOS YA CAPTURADOS EN CONVERSACIÓN ANTERIOR:
- RUT cliente: {state.client_rut or '(no capturado)'}
- Cliente verificado: {'Sí' if state.client_verified else 'No'}
- Nombre del cliente: {state.client_name or '(no capturado)'}
- Contacto del cliente: {state.client_contact or '(no capturado)'}
- Dirección: {state.address or '(no capturado)'}
- Zona/Comuna: {state.zone or '(no capturado)'}
- Producto identificado: {_product_info or '(no identificado)'}
- Descripción del problema: {state.problem_description or '(no capturado)'}
- Fecha: {state.target_date or '(no capturado)'}
- Horario: {state.window_start}-{state.window_end if state.window_start and state.window_end else '(no capturado)'}

Nuevo mensaje del usuario: {payload.message}

Instrucciones:
1. Extrae TODOS los nuevos datos del mensaje actual.
2. Recuerda y mantén los datos ya capturados (NO vuelvas a pedir lo que ya se tiene, incluido el RUT).
3. Si el RUT ya está verificado, NO vuelvas a pedirlo ni a ejecutar lookup_client_by_rut.
4. Si el producto ya está identificado, NO vuelvas a identificarlo.
5. Si falta información, pide SOLO lo que falta.
{instruccion_6}
"""

    mutable_state = MutableExtractedData({
        "client_rut": state.client_rut,
        "client_verified": state.client_verified,
        "client_id": state.client_id,
        "client_name": state.client_name,
        "client_contact": state.client_contact,
        "address": state.address,
        "zone": state.zone,
        "problem_description": state.problem_description,
        "identified_product": state.identified_product,
        "service_name": state.service_name,
        "target_date": state.target_date,
        "window_start": state.window_start,
        "window_end": state.window_end,
        "reschedule_visit_id": state.reschedule_visit_id,
    })

    session_history = chat_history_store.get(payload.session_id, [])

    async def _agent_stream():
        full_text = ""
        final_meta: dict = {}

        try:
            async for chunk in stream_message_with_agent(
                user_message=estado_previo_texto,
                chat_history=session_history,
                db=db,
                mutable_state=mutable_state,
            ):
                if "error" in chunk:
                    yield f"data: {json.dumps({'error': chunk['error']})}\n\n"
                    return

                if "text" in chunk:
                    full_text += chunk["text"]
                    yield f"data: {json.dumps({'text': chunk['text']})}\n\n"

                elif "tool" in chunk:
                    yield f"data: {json.dumps({'tool': chunk['tool']})}\n\n"

                elif chunk.get("done"):
                    final_meta = chunk

        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"
            return

        # Persistir historial y estado
        turn_history = chat_history_store.get(payload.session_id, [])
        turn_history.append((estado_previo_texto, full_text))
        chat_history_store[payload.session_id] = turn_history

        extracted = mutable_state.to_dict()
        state.client_rut = extracted.get("client_rut") or state.client_rut
        state.client_verified = extracted.get("client_verified") or state.client_verified
        state.client_id = extracted.get("client_id") or state.client_id
        state.client_name = extracted.get("client_name") or state.client_name
        state.client_contact = extracted.get("client_contact") or state.client_contact
        state.address = extracted.get("address") or state.address
        state.zone = extracted.get("zone") or state.zone
        state.problem_description = extracted.get("problem_description") or state.problem_description
        state.identified_product = extracted.get("identified_product") or state.identified_product
        state.service_name = extracted.get("service_name") or state.service_name
        state.target_date = extracted.get("target_date") or state.target_date
        state.window_start = extracted.get("window_start") or state.window_start
        state.window_end = extracted.get("window_end") or state.window_end
        # Sync directo desde el agente: None significa que el reagendado concluyó
        state.reschedule_visit_id = extracted.get("reschedule_visit_id")
        state.intent = "schedule"
        state.refresh_missing_fields()

        if mutable_state.offered_slots:
            state.set_offered_options(mutable_state.offered_slots)
            state.step = "showing_options"

        conversation_store[payload.session_id] = state

        yield f"data: {json.dumps({'done': True, 'session_id': payload.session_id, 'step': state.step, 'options': [o.model_dump() for o in state.offered_options], 'available_services': final_meta.get('available_services', []), 'extracted_data': extracted, 'visit_id': extracted.get('visit_id')})}\n\n"

    return StreamingResponse(_agent_stream(), media_type="text/event-stream")
