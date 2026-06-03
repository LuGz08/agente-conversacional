from datetime import datetime, time
from sqlalchemy import (
    Integer,
    String,
    ForeignKey,
    DateTime,
    Time,
    Boolean,
    Text,
    CheckConstraint,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    clients: Mapped[list["Client"]] = relationship(back_populates="zone")
    technicians: Mapped[list["Technician"]] = relationship(back_populates="zone")


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rut: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    contact: Mapped[str] = mapped_column(String(100), nullable=False)
    address: Mapped[str] = mapped_column(String(200), nullable=False)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id"), nullable=False)

    zone: Mapped["Zone"] = relationship(back_populates="clients")
    visits: Mapped[list["Visit"]] = relationship(back_populates="client")
    product_links: Mapped[list["ClienteProducto"]] = relationship(back_populates="client")


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    technician_links: Mapped[list["TechnicianSkill"]] = relationship(back_populates="skill")
    service_links: Mapped[list["ServiceSkill"]] = relationship(back_populates="skill")


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("duration_minutes > 0", name="ck_service_duration_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    skill_links: Mapped[list["ServiceSkill"]] = relationship(back_populates="service")
    visits: Mapped[list["Visit"]] = relationship(back_populates="service")


class ServiceSkill(Base):
    __tablename__ = "service_skills"
    __table_args__ = (
        UniqueConstraint("service_id", "skill_id", name="uq_service_skill"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), nullable=False)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id"), nullable=False)

    service: Mapped["Service"] = relationship(back_populates="skill_links")
    skill: Mapped["Skill"] = relationship(back_populates="service_links")


class Technician(Base):
    __tablename__ = "technicians"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    work_start: Mapped[time] = mapped_column(Time, nullable=False)
    work_end: Mapped[time] = mapped_column(Time, nullable=False)
    max_daily_visits: Mapped[int] = mapped_column(Integer, default=4)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    google_calendar_id: Mapped[str | None] = mapped_column(String(200), nullable=True)

    zone: Mapped["Zone"] = relationship(back_populates="technicians")
    skill_links: Mapped[list["TechnicianSkill"]] = relationship(back_populates="technician")
    visits: Mapped[list["Visit"]] = relationship(back_populates="technician")
    agenda_events: Mapped[list["AgendaEvent"]] = relationship(back_populates="technician")


class TechnicianSkill(Base):
    __tablename__ = "technician_skills"
    __table_args__ = (
        UniqueConstraint("skill_id", "technician_id", name="uq_technician_skill"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id"), nullable=False)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"), nullable=False)

    skill: Mapped["Skill"] = relationship(back_populates="technician_links")
    technician: Mapped["Technician"] = relationship(back_populates="skill_links")


class Visit(Base):
    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), nullable=False)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"), nullable=False)

    status: Mapped[str] = mapped_column(String(30), default="scheduled")

    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    observations: Mapped[str | None] = mapped_column(Text, nullable=True)
    google_calendar_event_id: Mapped[str | None] = mapped_column(String(200), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    client: Mapped["Client"] = relationship(back_populates="visits")
    service: Mapped["Service"] = relationship(back_populates="visits")
    technician: Mapped["Technician"] = relationship(back_populates="visits")
    agenda_events: Mapped[list["AgendaEvent"]] = relationship(back_populates="visit")

    __table_args__ = (
        Index("ix_visits_technician_starts_at", "technician_id", "starts_at"),
        UniqueConstraint("client_id", "technician_id", "starts_at", name="uq_visit_client_tech_start"),
    )

class AgendaEvent(Base):
    __tablename__ = "agenda_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    technician_id: Mapped[int] = mapped_column(ForeignKey("technicians.id"), nullable=False)
    visit_id: Mapped[int | None] = mapped_column(ForeignKey("visits.id"), nullable=True)

    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)

    technician: Mapped["Technician"] = relationship(back_populates="agenda_events")
    visit: Mapped["Visit"] = relationship(back_populates="agenda_events")


# =============================================================================
# TABLAS DE PRODUCTOS
# =============================================================================

class TipoProducto(Base):
    __tablename__ = "tipo_productos"

    id_tipo_producto: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre_tipo: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    productos: Mapped[list["Producto"]] = relationship(back_populates="tipo_producto")


class Marca(Base):
    __tablename__ = "marcas"

    id_marca: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre_marca: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    modelos: Mapped[list["Modelo"]] = relationship(back_populates="marca")
    productos: Mapped[list["Producto"]] = relationship(back_populates="marca")


class Modelo(Base):
    __tablename__ = "modelos"

    id_modelo: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    id_marca: Mapped[int] = mapped_column(ForeignKey("marcas.id_marca"), nullable=False)
    nombre_modelo: Mapped[str] = mapped_column(String(100), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)

    marca: Mapped["Marca"] = relationship(back_populates="modelos")
    productos: Mapped[list["Producto"]] = relationship(back_populates="modelo")


class Producto(Base):
    __tablename__ = "productos"

    id_producto: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    id_tipo_producto: Mapped[int] = mapped_column(ForeignKey("tipo_productos.id_tipo_producto"), nullable=False)
    id_marca: Mapped[int] = mapped_column(ForeignKey("marcas.id_marca"), nullable=False)
    id_modelo: Mapped[int] = mapped_column(ForeignKey("modelos.id_modelo"), nullable=False)
    descripcion: Mapped[str | None] = mapped_column(Text, nullable=True)
    caracteristicas_principales: Mapped[str | None] = mapped_column(Text, nullable=True)

    tipo_producto: Mapped["TipoProducto"] = relationship(back_populates="productos")
    marca: Mapped["Marca"] = relationship(back_populates="productos")
    modelo: Mapped["Modelo"] = relationship(back_populates="productos")
    cliente_links: Mapped[list["ClienteProducto"]] = relationship(back_populates="producto")


class ClienteProducto(Base):
    """Tabla intermedia many-to-many entre Client y Producto."""
    __tablename__ = "cliente_productos"
    __table_args__ = (
        UniqueConstraint("client_id", "id_producto", name="uq_cliente_producto"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False)
    id_producto: Mapped[int] = mapped_column(ForeignKey("productos.id_producto"), nullable=False)

    client: Mapped["Client"] = relationship(back_populates="product_links")
    producto: Mapped["Producto"] = relationship(back_populates="cliente_links")