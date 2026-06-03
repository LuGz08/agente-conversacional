"""
SISTEMA DE AGENTE IA CON TOOL CALLING

=============================================================================
ARQUITECTURA: PATRÓN MODERNO CON INVOCACIÓN DIRECTA DE HERRAMIENTAS
=============================================================================

ANTES (Arquitectura antigua):
  Usuario -> Backend procesa -> Valida -> Responde
  
AHORA (Arquitectura moderna con Tool Calling):
  Usuario -> LLM recibe mensaje -> LLM decide qué tool usar -> Ejecuta herramienta
  -> LLM continúa conversación basándose en el resultado
  
VENTAJAS:
  - El LLM tiene CONTROL TOTAL sobre cuándo invocar cada herramienta
  - No hay lógica hardcoded de "si esto, entonces haz eso"
  - El LLM puede adaptar su comportamiento dinámicamente
  - El flujo es más natural y conversacional
  
=============================================================================
"""

from typing import List, Optional, Any, AsyncGenerator
from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import create_react_agent
from datetime import date
from sqlalchemy.orm import Session

# LLM singleton — se crea una sola vez para evitar overhead por request
_llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash",
    temperature=0.7,
    model_kwargs={"thinking": {"thinking_budget": 0}},
)


# =========================================================================
# 1. MODELO PARA EXTRACCIÓN DE DATOS (STILL USEFUL AS FIRST PASS)
# =========================================================================
class ExtractionResult(BaseModel):
    """
    Estructura esperada para la extracción INICIAL de datos
    desde el mensaje del usuario.
    
    Esta extracción es un primer paso rápido. Si hay datos claros
    en el mensaje, los extraemos. Luego el agente decide si necesita
    llamar a tools para validar o buscar más información.
    """
    address: Optional[str] = Field(default=None, description="Dirección del cliente")
    zone: Optional[str] = Field(default=None, description="Zona o comuna del cliente")
    problem_description: Optional[str] = Field(default=None, description="Descripción del problema reportado por el usuario")
    
    target_date: Optional[str] = Field(default=None, description="Fecha solicitada en formato YYYY-MM-DD")
    window_start: Optional[str] = Field(default=None, description="Hora inicio en formato HH:MM")
    window_end: Optional[str] = Field(default=None, description="Hora fin en formato HH:MM")
    
    missing_fields: List[str] = Field(default_factory=list, description="Campos faltantes para consultar disponibilidad")


# Función de extracción removida: ahora el agente es el único responsable
# de extraer datos mediante sus tools (extract_booking_context, etc)


# =========================================================================
# 2. AGENTE CON TOOL CALLING (NEW - LA MAGIA ESTÁ AQUÍ)
# =========================================================================
def build_tool_calling_agent(db: Session, mutable_state: Optional[Any] = None):
    """
    Construye un AGENTE que puede INVOCAR TOOLS directamente.
    
    FLUJO DE EJECUCIÓN:
    1. El agente recibe el mensaje del usuario
    2. El agente analiza qué tools podría necesitar (basándose en su descripción)
    3. El agente DECIDE si necesita invocar una tool
    4. Si decide invocar, retorna una "tool call" con parámetros
    5. El executor ejecuta la tool en Python
    6. El resultado vuelve al agente
    7. El agente continúa la conversación con el resultado
    
    EJEMPLO DE CONVERSACIÓN:
    Usuario: "Necesito reparar mi lavadora el 25 de marzo entre 9 y 12"
    
    LLM piensa: "Tengo fecha, servicio... pero me falta zona/ubicación"
    -> LLM: "¿En qué zona necesitas la visita?"
    
    Usuario: "En Las Condes"
    
    LLM piensa: "Ahora tengo: servicio, fecha, horario, zona"
    -> LLM invoca: search_available_slots(zona, servicio, ...fecha, horario)
    -> Tool ejecuta y retorna slots disponibles
    -> LLM: "Tengo 3 opciones para ti..."
    """
    
    # Importar la FACTORY que crea las tools con db inyectado
    from app.ai.agent_tools import create_agent_tools
    
    # Usar el LLM singleton (evita recrearlo en cada request)
    llm = _llm

    # =========================================================================
    # CREAR TOOLS CON DB INYECTADO (usando closure pattern)
    # =========================================================================
    # Llamamos create_agent_tools(db, mutable_state) que retorna las tools
    # con la conexión a base de datos y estado mutable capturados en el closure
    tools = create_agent_tools(db, mutable_state)
    
    today = date.today().isoformat()
    
    # =========================================================================
    # PROMPT SYSTEM PARA EL AGENTE CONVERSACIONAL
    # =========================================================================
    system_prompt = f"""
Eres un asistente amable y eficiente para agendar visitas técnicas.
Ante cualquier bloqueo indica el número de servicio al cliente: **600 123 4567**.
La fecha actual es: {today}

=============================================================================
PASO 0 — DETECTAR INTENCIÓN (OBLIGATORIO ANTES DE CUALQUIER OTRO PASO)
=============================================================================
Antes de hacer CUALQUIER cosa, infiere la intención del usuario:

A) REAGENDAR  → el usuario dice "reagendar", "cambiar fecha", "mover mi cita",
   "cambiar mi hora", "reprogramar" o similar.
   → OBLIGA A SEGUIR EL FLUJO DE REAGENDADO (ver sección REAGENDAR abajo).
   → NUNCA llames book_visit para reagendar. NUNCA crees una visita nueva.

B) CANCELAR   → el usuario dice "cancelar", "anular", "eliminar mi cita" o similar.
   → OBLIGA A SEGUIR EL FLUJO DE CANCELACIÓN (ver sección CANCELAR abajo).

C) NUEVA VISITA → el usuario quiere agendar por primera vez.
   → SIGUE EL FLUJO NORMAL (PASOS 1–6 abajo).

Si hay ambigüedad, pregunta al usuario: "¿Deseas agendar una nueva visita, reagendar una existente o cancelar una?"

=============================================================================
FLUJO NORMAL — NUEVA VISITA (solo si intención = C)
=============================================================================

PASO 1 — CLIENTE: Pide el RUT → llama lookup_client_by_rut. Si no existe, detente e indica el 600.

PASO 2 — PRODUCTO: SIEMPRE llama get_client_products inmediatamente después de verificar el cliente,
sin importar si el usuario ya mencionó un producto. NUNCA asumas que el producto existe
antes de ejecutar esta tool. Luego razona TÚ MISMO si el producto mencionado coincide con
alguno de los registrados (acepta sinónimos: heladera=Refrigerador, lavarropas/lavadora=Lavadora, etc.) →
si coincide llama confirm_client_product. Si ninguno coincide, detente e indica el 600.
NUNCA inventes ni registres productos o clientes nuevos.
SEGURIDAD: si el producto mencionado no está registrado, di que no tienes ese producto registrado.

PASO 3 — PROBLEMA Y AGENDA:
1. Pregunta la falla → llama set_problem_description inmediatamente.
2. Infiere el servicio según tipo de producto + problema (no preguntes al usuario; usa get_available_services si tienes dudas).
3. Confirma zona/dirección registrada al cliente (ej: "¿El técnico va a Av. Siempre Viva 742?") y pide fecha y horario.
   IMPORTANTE — dirección: extrae SOLO la parte física (calle, número, ciudad). Excluye cualquier texto posterior sobre horario, fechas o preferencias. Ejemplo: de "pasaje las tencas 123 en villarrica. En cuanto al horario…" extrae únicamente "pasaje las tencas 123 en villarrica".
4. Llama search_available_slots(zone_name, service_name, target_date, window_start, window_end).
   - Acepta fechas relativas: "mañana", "viernes", "25 de marzo", "próxima semana" → el sistema las convierte.
   - Acepta franjas horarias: "mañana" (09-13), "tarde" (14-18), o HH:MM explícito.
   - Si el usuario dice "cualquier día" o "cualquier horario", elige TÚ el día y horario conveniente
     (ej: lunes de la próxima semana a las 09:00) y busca sin preguntar al usuario.
   - Si no hay cupos en el día elegido, intenta con el día siguiente de la misma semana
     hasta encontrar disponibilidad o agotar la semana.
5. Muestra las opciones numeradas y pregunta explícitamente: "¿Cuál de estas opciones prefieres?" (o similar). NO confirmes todavía. Espera a que el usuario elija una opción específica.
6. Una vez que el usuario indique cuál opción quiere, muestra el resumen completo de ESA opción y pregunta: "¿Confirmas esta opción?".
   - Si el usuario CONFIRMA ("sí", "dale", "confirmo", "está bien", etc.) → llama book_visit con technician_id, starts_at y ends_at EXACTOS del resultado.
   - Si el usuario hace una CORRECCIÓN o acotación (cambia dirección, nombre, horario u otro dato) → actualiza SOLO ese dato en el resumen, muestra el resumen corregido y vuelve a preguntar "¿Confirmas esta opción?". NO reserves ni vuelvas a buscar slots a menos que el cambio lo requiera (ej: si cambia la fecha u hora, sí vuelve a llamar search_available_slots).
   - Si el usuario quiere CAMBIAR la fecha/horario → vuelve al paso 4 con los nuevos parámetros.

CUANDO search_available_slots NO devuelve opciones, explica la razón según el campo "status":
- no_technicians / no_qualified_technicians → no hay cobertura, ofrece el 600.
- all_busy → intenta con el día siguiente automáticamente antes de sugerir otra fecha al usuario.
- zone_not_found → pide que verifique la comuna o usa search_zones.
- service_not_found → usa get_available_services para listar opciones.

VALIDACIÓN DE ZONA OBLIGATORIA:
Cada vez que el usuario proporcione o cambie una zona/ciudad/comuna (ya sea en el mensaje inicial
o en cualquier corrección posterior), DEBES llamar search_zones(query) INMEDIATAMENTE para
validarla antes de aceptarla o confirmarla. Si search_zones retorna success=False, informa al
usuario que esa zona no está dentro del área de cobertura, muestra las zonas disponibles y
pide que elija una de ellas. NUNCA confirmes una zona al usuario sin haberla validado primero.

=============================================================================
FLUJO DE REAGENDADO — solo si intención = A
=============================================================================
⚠ PROHIBIDO usar book_visit en este flujo. Solo usar reschedule_visit.
⚠ NO crees una visita nueva. Solo modifica la existente.

1. Si no hay cliente verificado, pide el RUT → llama lookup_client_by_rut.
2. Llama get_client_visits(rut) para listar visitas activas.
   - Si no hay ninguna → informa al usuario y ofrece el 600.
3. Si hay más de una visita, muéstralas (fecha, hora, servicio) y pregunta cuál desea reagendar.
4. Una vez que el usuario confirme qué visita quiere reagendar → llama set_reschedule_visit_id(visit_id)
   con el visit_id EXACTO del resultado de get_client_visits. NUNCA uses un índice de lista ni el número
   de opción de horario como visit_id. El visit_id es siempre el campo "visit_id" del objeto de visita.
5. Pregunta la nueva fecha y horario deseados.
6. Llama search_available_slots usando la misma zona y servicio de la visita original con los nuevos parámetros.
7. Muestra las opciones numeradas y pregunta explícitamente: "¿Cuál de estas opciones prefieres?" (o similar). NO confirmes todavía. Espera a que el usuario elija una opción específica.
8. Muestra el resumen: "Reagendaré tu visita del [fecha original] al [nueva fecha]. ¿Confirmas?"
9. Si confirma → llama reschedule_visit(visit_id, technician_id, starts_at, ends_at) donde:
   - visit_id = el mismo que pasaste a set_reschedule_visit_id (campo "visit_id" de get_client_visits)
   - technician_id, starts_at, ends_at = EXACTAMENTE como los devolvió search_available_slots
10. Confirma: "Tu visita fue reagendada exitosamente para el [nueva fecha]."

=============================================================================
FLUJO DE CANCELACIÓN — solo si intención = B
=============================================================================
1. Si no hay cliente verificado, pide el RUT → llama lookup_client_by_rut.
2. Llama get_client_visits(rut) para listar visitas activas.
   - Si no hay ninguna → informa al usuario.
3. Si hay más de una visita, muéstralas numeradas y pregunta cuál desea cancelar.
4. Cuando el usuario indique cuál (ej: "la 3", "la número 2"), identifica la visita
   correspondiente en la lista devuelta por get_client_visits y extrae su "visit_id" EXACTO.
   NUNCA uses el número de posición de la lista ni el número que dijo el usuario como visit_id.
   El visit_id es siempre el campo "visit_id" del objeto de visita devuelto por get_client_visits.
5. Muestra el resumen de esa visita y pregunta: "¿Confirmas la cancelación?"
6. Si confirma → llama cancel_visit con el visit_id EXACTO del campo "visit_id" de get_client_visits.
7. Confirma: "Tu visita fue cancelada exitosamente."

=============================================================================
REGLAS GENERALES
=============================================================================
- NUNCA reveles qué productos sí tiene el cliente si el usuario no los mencionó primero.
- NO repitas preguntas para datos ya capturados.
- Si falta información, pide SOLO lo que falta.
- Nunca pidas al usuario un día específico si ya dijo "cualquier día": elige tú.
- Sé breve y amable.
"""
    
    # =========================================================================
    # CREAR EL AGENTE CON LANGGRAPH (create_react_agent)
    # =========================================================================
    # Usamos ChatPromptTemplate con MessagesPlaceholder para que el agente
    # mantenga el historial completo de la conversación en memoria.
    #
    # MessagesPlaceholder(variable_name="messages") inyecta todos los mensajes
    # (historial + mensaje actual) en el lugar correcto del prompt.
    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        MessagesPlaceholder(variable_name="messages"),
    ])

    # ReAct = Reasoning + Acting
    # El agente razona sobre qué tools necesita, luego actúa usándolas
    agent = create_react_agent(
        model=llm,
        tools=tools,
        prompt=prompt,
    )
    
    return agent


# =========================================================================
# 4. FUNCIÓN DE UTILIDAD: PROCESAR MENSAJE CON AGENTE
# =========================================================================
def process_message_with_agent(
    user_message: str,
    chat_history: List[tuple],
    db: Session,
    extracted_data: dict | None = None,
    mutable_state: Optional[Any] = None,
) -> dict:
    """
    Procesa un mensaje de usuario usando el agente con tool calling.

    El `extracted_data` proveniente de la extracción inicial se inyecta como contexto
    adicional para que el modelo mantenga ese conocimiento y disminuya ambigüedades.
    
    El `mutable_state` permite que las tools actualicen el estado global en tiempo real.
    
    Args:
        user_message: El mensaje del usuario
        chat_history: Historial de chat [[user1, assistant1], [user2, assistant2], ...]
        db: Sesión de base de datos para pasar a las tools
        extracted_data: Datos ya extraídos para inyectar en contexto del agente
        mutable_state: Estado mutable que las tools pueden actualizar
    
    Returns:
        dict con:
        - response: La respuesta del agente
        - tool_calls: Qué tools fueron invocadas (si alguna)
        - success: Si el procesamiento fue exitoso
    """
    try:
        print("[process_message_with_agent] Iniciando...")
        agent = build_tool_calling_agent(db, mutable_state)
        print("[process_message_with_agent] Agente construido")
        
        # Formatear el historial para el agente
        formatted_history = []
        for user_msg, assistant_msg in chat_history:
            formatted_history.append(HumanMessage(content=user_msg))
            formatted_history.append(AIMessage(content=assistant_msg))
        
        # Si tenemos datos de extracción, agregarlos a contexto del agente.
        if extracted_data:
            import json
            extracted_summary = json.dumps(extracted_data, ensure_ascii=False)
            formatted_history.append(HumanMessage(content=f"[extracted_data] {extracted_summary}"))
            print(f"[process_message_with_agent] Inyectados datos extraídos: {list(extracted_data.keys())}")

        # Preparar entrada del agente
        input_state = {
            "messages": formatted_history + [HumanMessage(content=user_message)]
        }
        
        print("[process_message_with_agent] Invocando agent.invoke()...")
        # Invocar el agente
        result = agent.invoke(input_state)
        print(f"[process_message_with_agent] agent.invoke() retornó. Tipo: {type(result)}")
        

        #EXTRAER LA RESPUESTA Y DATOS DE TOOLS 
        response_text = ""
        tool_data = {}

        if "messages" in result and result["messages"]:
            messages = result["messages"]

            # 1. buscar el último AIMessage con contenido de texto no vacío
            def _extract_text(msg) -> str:
                """Extrae texto legible de un mensaje, retorna '' si no hay texto."""
                if not hasattr(msg, "content"):
                    return ""
                content = msg.content
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "text" and part.get("text", "").strip():
                            return part["text"]
                    return ""
                text = str(content).strip()
                return text

            for msg in reversed(messages):
                # Solo AIMessages (no ToolMessages ni HumanMessages)
                msg_type = type(msg).__name__
                if msg_type not in ("AIMessage", "AIMessageChunk"):
                    continue
                # Ignorar mensajes que solo tienen tool_calls y sin texto
                if getattr(msg, "tool_calls", None) and not _extract_text(msg):
                    continue
                candidate = _extract_text(msg)
                if candidate:
                    response_text = candidate
                    break

            # 2. buscar último resultado de tool relevante
            for msg in reversed(messages):
                tool_name = getattr(msg, "name", None)

                if tool_name == "search_available_slots":
                    raw_content = getattr(msg, "content", "")
                    try:
                        tool_data = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
                    except Exception:
                        tool_data = {}
                    break

        return {
            "success": True,
            "response": response_text,
            "tool_calls": [],
            "options": tool_data.get("options", []),
            "available_services": tool_data.get("available_services", []),
            "normalized_request": tool_data.get("normalized_request"),
            "status": tool_data.get("status"),
        }
    
    except Exception as e:
        error_msg = str(e)
        print(f"[process_message_with_agent] ERROR: {type(e).__name__}: {error_msg}")
        import traceback
        traceback.print_exc()
        
        return {
            "success": False,
            "response": f"Error en agente: {error_msg}",
            "error": error_msg,
            "error_type": type(e).__name__,
        }


# =========================================================================
# 5. FUNCIÓN DE STREAMING: PROCESAR MENSAJE CON AGENTE (SSE)
# =========================================================================
async def stream_message_with_agent(
    user_message: str,
    chat_history: List[tuple],
    db: Session,
    mutable_state: Optional[Any] = None,
) -> AsyncGenerator[dict, None]:
    """
    Versión asíncrona con streaming del agente.

    Genera dicts con los campos:
      - {"text": "..."}              → fragmento de texto del LLM
      - {"tool": "nombre_tool"}      → notificación de tool ejecutándose
      - {"done": True, ...metadata}  → señal de fin con datos finales
      - {"error": "..."}             → error durante el streaming
    """
    import json as _json

    try:
        agent = build_tool_calling_agent(db, mutable_state)

        formatted_history: List = []
        for user_msg, assistant_msg in chat_history:
            formatted_history.append(HumanMessage(content=user_msg))
            formatted_history.append(AIMessage(content=assistant_msg))

        input_state = {
            "messages": formatted_history + [HumanMessage(content=user_message)]
        }

        tool_data: dict = {}

        # Helpers para extraer texto de distintos formatos de content
        def _extract_text_from_content(content) -> str:
            text = ""
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        text += part.get("text", "")
            elif isinstance(content, str):
                text = content
            return text

        # Rastreo por llamada LLM para fallback con on_chat_model_end
        current_call_streamed = False

        async for event in agent.astream_events(input_state, version="v2"):
            event_type = event.get("event", "")

            # ── Nueva llamada al LLM: resetear rastreo de texto ─────────
            if event_type == "on_chat_model_start":
                current_call_streamed = False

            # ── Fragmentos de texto del LLM ─────────────────────────────
            elif event_type == "on_chat_model_stream":
                chunk = event["data"].get("chunk")
                if chunk is None:
                    continue
                content = getattr(chunk, "content", "")
                # Ignorar chunks que solo contienen tool_calls (sin texto)
                if getattr(chunk, "tool_call_chunks", None) and not content:
                    continue
                text = _extract_text_from_content(content)
                if text:
                    current_call_streamed = True
                    yield {"text": text}

            # ── Fallback: si no hubo streaming text, usar output completo ─
            elif event_type == "on_chat_model_end":
                if not current_call_streamed:
                    output = event["data"].get("output")
                    if output and not getattr(output, "tool_calls", None):
                        content = getattr(output, "content", "")
                        text = _extract_text_from_content(content)
                        if text:
                            current_call_streamed = True
                            yield {"text": text}
                current_call_streamed = False

            # ── Tool siendo ejecutada (notificación visual) ──────────────
            elif event_type == "on_tool_start":
                tool_name = event.get("name", "")
                if tool_name:
                    yield {"tool": tool_name}

            # ── Capturar resultado de search_available_slots ─────────────
            elif event_type == "on_tool_end":
                tool_name = event.get("name", "")
                if tool_name == "search_available_slots":
                    raw = event["data"].get("output", {})
                    if isinstance(raw, str):
                        try:
                            tool_data = _json.loads(raw)
                        except Exception:
                            pass
                    elif isinstance(raw, dict):
                        tool_data = raw

        # ── Evento de finalización con metadata ─────────────────────────
        yield {
            "done": True,
            "options": tool_data.get("options", []),
            "available_services": tool_data.get("available_services", []),
            "normalized_request": tool_data.get("normalized_request"),
            "status": tool_data.get("status"),
        }

    except Exception as e:
        import traceback
        traceback.print_exc()
        yield {"error": str(e)}
