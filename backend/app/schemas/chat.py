"""

Este módulo define los esquemas de datos para las solicitudes y respuestas del chatbot.

"""
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str
    session_id: str = Field(..., example="session-lucas-001")


class ChatResponse(BaseModel):
    session_id: str
    intent: str
    step: str
    extracted_data: dict
    response_text: str
    options: list[dict] = Field(default_factory=list)
    available_services: list[str] = Field(default_factory=list)
    selected_option_index: int | None = None
    visit_id: int | None = None