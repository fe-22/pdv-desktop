from datetime import datetime

from pydantic import BaseModel, Field


APPOINTMENT_STATUSES = {
    "Agendado",
    "Confirmado",
    "Em atendimento",
    "Finalizado",
    "Cancelado",
    "Faltou",
}


class BeautyProfessionalBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    commission_rate: float = 0.0
    phone: str | None = Field(default=None, max_length=30)
    work_days: str | None = Field(default=None, max_length=120)
    work_hours: str | None = Field(default=None, max_length=120)
    sales_goal: float = 0.0
    active: bool = True


class BeautyProfessionalCreate(BeautyProfessionalBase):
    pass


class BeautyProfessionalUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    specialty: str | None = Field(default=None, max_length=120)
    commission_rate: float | None = None
    phone: str | None = Field(default=None, max_length=30)
    work_days: str | None = Field(default=None, max_length=120)
    work_hours: str | None = Field(default=None, max_length=120)
    sales_goal: float | None = None
    active: bool | None = None


class BeautyProfessionalRead(BeautyProfessionalBase):
    id: int

    class Config:
        from_attributes = True


class BeautyServiceBase(BaseModel):
    description: str = Field(min_length=1, max_length=160)
    duration_minutes: int = Field(default=60, ge=1, le=1440)
    price: float = 0.0
    commission_rate: float = 0.0
    active: bool = True


class BeautyServiceCreate(BeautyServiceBase):
    pass


class BeautyServiceUpdate(BaseModel):
    description: str | None = Field(default=None, min_length=1, max_length=160)
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    price: float | None = None
    commission_rate: float | None = None
    active: bool | None = None


class BeautyServiceRead(BeautyServiceBase):
    id: int

    class Config:
        from_attributes = True


class BeautyPaymentBase(BaseModel):
    description: str = Field(min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    amount: float = Field(gt=0)
    paid_at: datetime
    notes: str | None = None


class BeautyPaymentCreate(BeautyPaymentBase):
    pass


class BeautyPaymentRead(BeautyPaymentBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True


class BeautyAppointmentCreate(BaseModel):
    client_name: str = Field(min_length=1, max_length=120)
    client_phone: str | None = Field(default=None, max_length=30)
    client_document: str | None = Field(default=None, max_length=30)
    professional_id: int
    service_id: int
    start_at: datetime
    end_at: datetime | None = None
    status: str = "Agendado"
    notes: str | None = None


class BeautyAppointmentUpdate(BaseModel):
    client_name: str | None = Field(default=None, min_length=1, max_length=120)
    client_phone: str | None = Field(default=None, max_length=30)
    client_document: str | None = Field(default=None, max_length=30)
    professional_id: int | None = None
    service_id: int | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    status: str | None = None
    notes: str | None = None


class BeautyAppointmentStatusUpdate(BaseModel):
    status: str


class BeautyAppointmentRead(BaseModel):
    id: int
    client_name: str
    client_phone: str | None
    client_document: str | None
    professional_id: int
    professional_name: str
    service_id: int
    service_description: str
    service_price: float
    start_at: datetime
    end_at: datetime
    status: str
    notes: str | None
    created_at: datetime
