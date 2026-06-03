# Agente de Visitas Técnicas — MVP

## Índice

- [Resumen](#resumen)
- [Stack tecnológico](#stack-tecnológico)
- [Arquitectura](#arquitectura)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Puesta en marcha](#puesta-en-marcha)
  - [Requisitos previos](#requisitos-previos)
  - [Backend](#backend)
  - [Frontend](#frontend)
- [Variables de entorno](#variables-de-entorno)
- [Base de datos](#base-de-datos)
- [Google Calendar — OAuth2](#google-calendar--oauth2)
- [Modelo de datos](#modelo-de-datos)
- [Flujo general del sistema](#flujo-general-del-sistema)
- [Lógica del scheduler](#lógica-del-scheduler)
- [Endpoints](#endpoints)
- [Deuda técnica y próximos pasos](#deuda-técnica-y-próximos-pasos)

---

## Resumen

MVP de un agente conversacional que gestiona el agendamiento de visitas técnicas a domicilio. El usuario interactúa en lenguaje natural; el agente extrae los datos necesarios (zona, servicio, fecha, horario), busca técnicos disponibles con las habilidades requeridas y ofrece hasta 3 opciones de slot. Una vez confirmada la opción, el sistema registra la visita en la base de datos y crea el evento en Google Calendar.

## Stack tecnológico

| Capa | Tecnología |
|---|---|
| Backend | Python 3.11 · FastAPI · Uvicorn |
| ORM / BD | SQLAlchemy 2 · PostgreSQL · psycopg3 |
| IA | LangChain · LangGraph (ReAct) · Gemini 2.5 Flash |
| Calendario | Google Calendar API · OAuth2 Authorization Code Flow |
| Frontend | React · Vite · TailwindCSS |
| Validación | Pydantic v2 |

## Arquitectura

El sistema sigue un patrón **ReAct agent con tool calling**:

```
Usuario
  │  mensaje en lenguaje natural
  ▼
POST /chat  ──►  Agente LangGraph (Gemini 2.5 Flash)
                      │
                      │  decide qué tool invocar
                      ▼
              ┌───────────────────────┐
              │  agent_tools.py       │
              │  · lookup_client      │
              │  · resolve_zone       │
              │  · resolve_service    │
              │  · search_slots       │
              │  · confirm_visit      │
              │  · reschedule_visit   │
              │  · cancel_visit       │
              └──────────┬────────────┘
                         │
              ┌──────────▼────────────┐
              │  scheduler.py  +      │
              │  calendar_service.py  │
              │  (PostgreSQL + GCal)  │
              └───────────────────────┘
```

El LLM tiene control total sobre el flujo: no hay lógica hardcodeada de "si X entonces Y". El agente solicita los datos que faltan, valida contra la base de datos y confirma la reserva directamente.

## Estructura del proyecto

```text
agente-visitas-tecnicas/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app, endpoints, CORS
│   │   ├── seed.py                  # Datos de prueba
│   │   ├── ai/
│   │   │   ├── ai_agent.py          # Build del agente LangGraph
│   │   │   └── agent_tools.py       # Tools inyectadas al agente
│   │   ├── core/
│   │   │   ├── database.py          # Engine y sesión SQLAlchemy
│   │   │   ├── models.py            # Modelos ORM
│   │   │   └── oauth2.py            # Gestión de credenciales OAuth2
│   │   ├── schemas/
│   │   │   ├── availability.py
│   │   │   └── chat.py
│   │   ├── services/
│   │   │   ├── calendar_service.py  # Google Calendar API
│   │   │   ├── conversation_manager.py
│   │   │   ├── conversation_state.py
│   │   │   └── scheduler.py         # Motor de slots
│   │   └── utils/
│   │       ├── basic_extractor.py
│   │       └── time_parser.py
│   ├── oauth2_client.json           # Credenciales OAuth2 (no commitear)
│   ├── token.json                   # Token almacenado (no commitear)
│   ├── requirements.txt
│   └── .env                         # Variables de entorno (no commitear)
└── frontend/
    ├── src/
    │   ├── App.jsx                  # Chat UI
    │   └── main.jsx
    ├── index.html
    ├── package.json
    └── vite.config.js
```

## Puesta en marcha

### Requisitos previos

- Python 3.11+
- Node.js 18+
- PostgreSQL 15+
- Cuenta de Google Cloud con la API de Calendar habilitada

### Backend

```powershell
cd backend

# 1. Crear y activar entorno virtual
python -m venv .venv
.venv\Scripts\Activate        # PowerShell

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Configurar variables de entorno (ver sección siguiente)
# Crear backend/.env

# 4. Crear la base de datos en PostgreSQL
# CREATE DATABASE prototype_mvp;

# 5. Levantar el servidor (crea las tablas automáticamente)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 6. (Opcional) Poblar con datos de prueba
python -m app.seed
```

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

Abrir `http://localhost:5173`.

> El backend tiene CORS habilitado para `http://localhost:5173` y `http://localhost:3000`.

## Variables de entorno

Crear `backend/.env` con los siguientes valores:

```env
# Base de datos
DATABASE_URL=postgresql+psycopg://postgres:TU_PASSWORD@localhost:5432/prototype_mvp

# Google Gemini
GOOGLE_API_KEY=TU_API_KEY

# Google Calendar — OAuth2
GOOGLE_OAUTH2_CLIENT_FILE=oauth2_client.json
GOOGLE_TOKEN_FILE=token.json
GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback
GOOGLE_CALENDAR_TIMEZONE=America/Santiago
```

## Base de datos

Las tablas se crean automáticamente al iniciar el servidor (`Base.metadata.create_all`). Para poblar datos de prueba:

```bash
python -m app.seed
```

### Diagrama de la Base de Datos

![Diagrama de base de datos](diagrama_bd.png)

## Google Calendar — OAuth2

La integración usa **OAuth2 Authorization Code Flow**. El token se persiste en `token.json` y se refresca automáticamente.

**Primera autorización:**

1. Levantar el backend.
2. Acceder desde el navegador a `http://localhost:8000/auth/google`.
3. Completar el flujo de autorización de Google.
4. El token queda guardado en `token.json` y el calendario ya está operativo.

A partir de ese punto, las operaciones de creación y eliminación de eventos en Google Calendar son automáticas como parte del flujo de confirmación/cancelación de visitas.

> `oauth2_client.json` y `token.json` **no deben** incluirse en el repositorio.

## Modelo de datos

| Tabla | Descripción |
|---|---|
| `zones` | Catálogo de zonas de cobertura |
| `clients` | Clientes con RUT, datos de contacto y zona |
| `products` | Productos registrados por cliente |
| `skills` | Catálogo de habilidades técnicas |
| `services` | Catálogo de servicios disponibles |
| `service_skills` | Skills requeridas por cada servicio |
| `technicians` | Técnicos con zona asignada |
| `technician_skills` | Skills que posee cada técnico |
| `visits` | Visitas agendadas (con `google_event_id`) |
| `agenda_events` | Eventos de agenda del técnico (visita, bloqueo, descanso) |

## Flujo general del sistema

1. El usuario envía un mensaje en lenguaje natural.
2. El agente (LangGraph ReAct) analiza el mensaje y decide qué herramientas usar.
3. Las tools validan zona, servicio y cliente contra la base de datos.
4. El scheduler busca técnicos con las skills requeridas y revisa conflictos de agenda.
5. El agente propone hasta 3 opciones de slot al usuario.
6. El usuario confirma una opción.
7. El sistema registra la visita en `visits` y `agenda_events`, y crea el evento en Google Calendar.

### Diagrama de Flujos

![Diagrama de flujos](diagrama_de_flujos.png)

## Lógica del scheduler

1. Resolver la zona solicitada (tolerante a errores tipográficos).
2. Resolver el servicio solicitado y obtener sus skills requeridas.
3. Buscar técnicos activos en esa zona.
4. Filtrar técnicos que cumplan **todas** las skills requeridas.
5. Revisar conflictos en `agenda_events` por técnico.
6. Generar slots cada 30 minutos dentro de la ventana horaria solicitada.
7. Devolver hasta 3 opciones, ordenadas por técnico y horario.

**Reglas:**
- El técnico debe estar activo.
- El técnico debe pertenecer a la zona del cliente.
- Debe cumplir el 100 % de las skills del servicio.
- El slot debe caer dentro del horario laboral del técnico.
- No puede superponerse con eventos existentes (buffer de 30 min incluido).

## Endpoints

### `GET /`

Health check.

```json
{ "message": "API del MVP funcionando" }
```

### `GET /auth/google`

Inicia el flujo de autorización OAuth2 con Google Calendar. Redirige al consentimiento de Google.

### `GET /auth/google/callback`

Callback OAuth2. Guarda el token y redirige al frontend con confirmación.

### `POST /availability`

Consulta disponibilidad con datos estructurados (sin pasar por el agente).

**Request:**
```json
{
  "zone": "Villarrica",
  "service_name": "Reparación de lavadora",
  "target_date": "2026-03-12",
  "window_start": "09:00",
  "window_end": "13:00"
}
```

**Respuesta con opciones:**
```json
{
  "options": [
    {
      "technician_id": 2,
      "technician_name": "Camila Reyes",
      "starts_at": "2026-03-12T10:00:00",
      "ends_at": "2026-03-12T11:00:00"
    }
  ],
  "message": "Encontré opciones disponibles.",
  "available_services": []
}
```

### `POST /chat`

Endpoint principal del agente conversacional. Recibe texto libre y gestiona todo el flujo.

**Request:**
```json
{
  "message": "Hola, soy María. Necesito una reparación de lavadora en Villarrica para el viernes entre 09:00 y 13:00.",
  "session_id": "ssn-abc123"
}
```

**Respuesta:**
```json
{
  "response": "Encontré 2 opciones disponibles para el viernes...",
  "session_id": "ssn-abc123"
}
```

El endpoint también soporta **streaming** (`POST /chat/stream`) para respuestas token a token.

## Deuda técnica y próximos pasos

| Ítem | Descripción |
|---|---|
| Autenticación de usuarios | JWT o sesiones para el panel de clientes/técnicos |
| Token OAuth2 por técnico | Actualmente un solo token administrador; escalar a token por técnico |
| Cálculo de tiempo de traslado | Integrar Maps API para estimar desplazamiento entre visitas |
| Panel de administración | Vista de agenda, técnicos y visitas para el operador |
| Notificaciones | Email/WhatsApp al confirmar, reprogramar o cancelar |
| Tests automatizados | Cobertura de scheduler, tools y endpoints principales |
| Despliegue | Dockerizar backend y frontend; configurar CI/CD |
