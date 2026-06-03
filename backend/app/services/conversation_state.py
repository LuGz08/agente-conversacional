"""

En este archivo solo se define la estructura.
La lógica de manejo del estado se encuentra en conversation_manager.py

"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


IntentType = Literal[
    "schedule",
    "reschedule",
    "cancel",
    "unknown",
]

#determina en qué paso del proceso de conversación estamos.
StepType = Literal[
    "start",
    "detect_intent",
    "collect_service",
    "collect_contact",
    "collect_address",
    "collect_availability",
    "clarify_availability",
    "searching_slots",
    "showing_options",
    "awaiting_slot_confirmation",
    "ready_to_book",
    "completed",
    "cancelled",
]


class SlotOptionState(BaseModel):
    technician_id: int
    technician_name: str
    starts_at: str
    ends_at: str


class ConversationState(BaseModel):
    session_id: str

    intent: IntentType = "unknown"
    step: StepType = "start"

    client_rut: str | None = None
    client_verified: bool = False

    client_id: int | None = None
    client_name: str | None = None
    client_contact: str | None = None

    service_name: str | None = None
    service_id: int | None = None

    problem_description: str | None = None
    identified_product: dict | None = None

    zone: str | None = None
    address: str | None = None

    target_date: str | None = None
    window_start: str | None = None
    window_end: str | None = None

    missing_fields: list[str] = Field(default_factory=list)

    available_services: list[str] = Field(default_factory=list)
    offered_options: list[SlotOptionState] = Field(default_factory=list)
    selected_option_index: int | None = None

    reschedule_visit_id: int | None = None

    last_user_message: str | None = None
    last_agent_message: str | None = None

    def refresh_missing_fields(self) -> None:
        missing: list[str] = []

        if self.intent == "schedule":
            if not self.client_rut:
                missing.append("client_rut")
            if not self.identified_product:
                missing.append("identified_product")
            if not self.problem_description:
                missing.append("problem_description")
            if not self.zone:
                missing.append("zone")
            if not self.address:
                missing.append("address")
            if not self.target_date:
                missing.append("target_date")
            if not self.window_start:
                missing.append("window_start")
            if not self.window_end:
                missing.append("window_end")

        self.missing_fields = missing

    def has_minimum_data_for_search(self) -> bool:
        required = [
            self.service_name,
            self.zone,
            self.target_date,
            self.window_start,
            self.window_end,
        ]
        return all(required)

    def has_minimum_data_for_booking(self) -> bool:
        return all([
            self.client_id is not None,
            self.service_id is not None,
            self.get_selected_option() is not None,
        ])

    def clear_offered_options(self) -> None:
        self.offered_options = []
        self.selected_option_index = None

    def set_offered_options(self, options: list[dict]) -> None:
        self.offered_options = [
            SlotOptionState(**option) for option in options
        ]
        self.selected_option_index = None

    def select_option(self, option_index: int) -> bool:
        if 0 <= option_index < len(self.offered_options):
            self.selected_option_index = option_index
            return True
        return False

    def get_selected_option(self) -> SlotOptionState | None:
        if self.selected_option_index is None:
            return None
        if not (0 <= self.selected_option_index < len(self.offered_options)):
            return None
        return self.offered_options[self.selected_option_index]


# ---------------------------------------------------------------------------
# Acto conversacional inferido
# ---------------------------------------------------------------------------

UserActionType = Literal[
    "ask_services_list",
    "provide_service",
    "select_option",
    "confirm_booking",
    "reject_booking",
    "ask_reschedule",
    "ask_cancel",
    "unknown",
]


class UserAction(BaseModel):
    action: UserActionType = "unknown"
    confidence: float = 0.0
    payload: dict[str, Any] = Field(default_factory=dict)