"""
Utilidades OAuth2 para integración con Google Calendar.

Flujo (Authorization Code + PKCE):
  1. GET /auth/google            → redirige al consent screen de Google
  2. GET /auth/google/callback   → intercambia el code por tokens y guarda token.json
  3. calendar_service.py         → carga el token desde token.json en cada operación

Variables de entorno usadas:
  GOOGLE_OAUTH2_CLIENT_FILE   → ruta al JSON de credenciales OAuth2 (tipo "Web application")
                                  descargado desde Google Cloud Console.
                                  Default: oauth2_client.json
  GOOGLE_TOKEN_FILE           → ruta donde se persiste el token de acceso/refresco.
                                  Default: token.json
  GOOGLE_REDIRECT_URI         → URI de callback registrada en Google Cloud Console.
                                  Default: http://localhost:8000/auth/google/callback
"""

import os
import logging

# Nota: OAUTHLIB_INSECURE_TRANSPORT se setea en app/main.py al inicio del proceso.
# No se repite aquí para evitar duplicación.

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import Flow

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar"]

_CLIENT_FILE = os.environ.get("GOOGLE_OAUTH2_CLIENT_FILE", "oauth2_client.json")
_TOKEN_FILE = os.environ.get("GOOGLE_TOKEN_FILE", "token.json")
_REDIRECT_URI = os.environ.get(
    "GOOGLE_REDIRECT_URI", "http://localhost:8000/auth/google/callback"
)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def build_flow() -> Flow:
    """
    Construye el flujo OAuth2 a partir del archivo de credenciales del cliente.
    Lanza FileNotFoundError si GOOGLE_OAUTH2_CLIENT_FILE no existe.
    """
    if not os.path.isfile(_CLIENT_FILE):
        raise FileNotFoundError(
            f"Archivo de credenciales OAuth2 no encontrado: '{_CLIENT_FILE}'. "
            "Descárgalo desde Google Cloud Console (Credenciales → OAuth 2.0 → "
            "tipo 'Aplicación web') y colócalo en la raíz de backend/."
        )
    return Flow.from_client_secrets_file(
        _CLIENT_FILE,
        scopes=SCOPES,
        redirect_uri=_REDIRECT_URI,
    )


def get_credentials() -> Credentials | None:
    """
    Carga las credenciales OAuth2 desde token.json.
    Si el token está expirado y hay refresh_token, lo renueva automáticamente.
    Retorna None si no existe token o no es válido.
    """
    if not os.path.isfile(_TOKEN_FILE):
        logger.warning(
            "[OAuth2] token.json no encontrado. Visita /auth/google para autorizar."
        )
        return None

    try:
        creds = Credentials.from_authorized_user_file(_TOKEN_FILE, SCOPES)
    except Exception as exc:
        logger.error("[OAuth2] Error leyendo token.json: %s", exc)
        return None

    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_credentials(creds)
            logger.info("[OAuth2] Token renovado automáticamente.")
        except Exception as exc:
            logger.error("[OAuth2] Error renovando token: %s", exc)
            return None

    if not creds.valid:
        logger.warning("[OAuth2] Token inválido. Visita /auth/google para reautorizar.")
        return None

    return creds


def save_credentials(creds: Credentials) -> None:
    """Persiste las credenciales OAuth2 en token.json."""
    try:
        with open(_TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        logger.info("[OAuth2] Token guardado en '%s'.", _TOKEN_FILE)
    except Exception as exc:
        logger.error("[OAuth2] Error guardando token: %s", exc)


def is_authorized() -> bool:
    """Retorna True si existe un token válido (o renovable)."""
    return get_credentials() is not None
