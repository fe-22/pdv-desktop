from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class BeautyProfessional(Base):
    __tablename__ = "beauty_professionals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    specialty: Mapped[str | None] = mapped_column(String(120), nullable=True)
    commission_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    work_days: Mapped[str | None] = mapped_column(String(120), nullable=True)
    work_hours: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sales_goal: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    owner_login: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)

    appointments: Mapped[list["BeautyAppointment"]] = relationship(back_populates="professional")


class BeautyService(Base):
    __tablename__ = "beauty_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    description: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    commission_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    owner_login: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)

    appointments: Mapped[list["BeautyAppointment"]] = relationship(back_populates="service")


class BeautyAppointment(Base):
    __tablename__ = "beauty_appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    client_phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    client_document: Mapped[str | None] = mapped_column(String(30), nullable=True)
    professional_id: Mapped[int] = mapped_column(ForeignKey("beauty_professionals.id"), nullable=False)
    service_id: Mapped[int] = mapped_column(ForeignKey("beauty_services.id"), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Agendado", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_login: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    professional: Mapped[BeautyProfessional] = relationship(back_populates="appointments")
    service: Mapped[BeautyService] = relationship(back_populates="appointments")


class BeautyPayment(Base):
    __tablename__ = "beauty_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    description: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    paid_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_login: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
