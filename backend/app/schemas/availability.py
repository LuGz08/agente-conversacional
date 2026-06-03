"""

Este módulo define los esquemas de datos utilizados en la aplicación para validar y estructurar las 
solicitudes y respuestas relacionadas con la disponibilidad de técnicos para visitas técnicas.
Utiliza Pydantic para la validación de datos, asegurando que 
las entradas cumplan con los formatos esperados y que las reglas de negocio se apliquen correctamente.

"""
from datetime import date, datetime
from pydantic import BaseModel, Field, field_validator, model_validator


class AvailabilityRequest(BaseModel):
    zone: str = Field(..., example="Villarrica")
    service_name: str = Field(..., example="Reparación de lavadora")
    target_date: date = Field(..., example="2026-03-12")
    window_start: str = Field(..., example="09:00")
    window_end: str = Field(..., example="13:00")

    @field_validator("zone", "service_name")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Este campo no puede estar vacío")
        return value

    @field_validator("window_start", "window_end")
    @classmethod
    def validate_hour_format(cls, value: str) -> str:
        try:
            datetime.strptime(value.strip(), "%H:%M")
        except ValueError:
            raise ValueError("La hora debe tener formato HH:MM, por ejemplo 09:00")
        return value.strip()

    @field_validator("target_date")
    @classmethod
    def validate_target_date_not_past(cls, value: date) -> date:
        today = date.today()
        if value < today:
            raise ValueError("La fecha no puede estar en el pasado")
        return value

    @model_validator(mode="after")
    def validate_time_window(self):
        start = datetime.strptime(self.window_start, "%H:%M")
        end = datetime.strptime(self.window_end, "%H:%M")

        if start >= end:
            raise ValueError("La hora de inicio debe ser menor que la hora de término")

        total_minutes = int((end - start).total_seconds() / 60)

        if total_minutes < 30:
            raise ValueError("La ventana horaria debe ser de al menos 30 minutos")

        return self


class SlotOption(BaseModel):
    technician_id: int
    technician_name: str
    starts_at: str
    ends_at: str


class AvailabilityResponse(BaseModel):
    options: list[SlotOption]
    message: str
    available_services: list[str] = []