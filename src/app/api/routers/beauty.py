from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import db_session
from app.api.schemas.beauty import (
    APPOINTMENT_STATUSES,
    BeautyAppointmentCreate,
    BeautyAppointmentRead,
    BeautyAppointmentStatusUpdate,
    BeautyAppointmentUpdate,
    BeautyPaymentCreate,
    BeautyPaymentRead,
    BeautyProfessionalCreate,
    BeautyProfessionalRead,
    BeautyProfessionalUpdate,
    BeautyServiceCreate,
    BeautyServiceRead,
    BeautyServiceUpdate,
)
from app.db.models.beauty import BeautyAppointment, BeautyPayment, BeautyProfessional, BeautyService

router = APIRouter(prefix="/beauty", tags=["beauty"])


def _get_client_login(request: Request) -> str:
    login = (request.headers.get("X-Client-Login") or "").strip()
    if not login:
        raise HTTPException(status_code=401, detail="Sessão inválida para este recurso.")
    return login


def _owned(model, owner_login: str):
    return model.owner_login == owner_login


def _apply_update(model, payload) -> None:
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(model, key, value)


def _validate_status(status: str) -> str:
    status = (status or "").strip()
    if status not in APPOINTMENT_STATUSES:
        raise HTTPException(status_code=400, detail="Status de agendamento inválido.")
    return status


async def _get_professional(db: AsyncSession, owner_login: str, professional_id: int) -> BeautyProfessional:
    res = await db.execute(
        select(BeautyProfessional).where(
            BeautyProfessional.id == professional_id,
            _owned(BeautyProfessional, owner_login),
        )
    )
    professional = res.scalar_one_or_none()
    if not professional:
        raise HTTPException(status_code=404, detail="Profissional não encontrado.")
    return professional


async def _get_service(db: AsyncSession, owner_login: str, service_id: int) -> BeautyService:
    res = await db.execute(
        select(BeautyService).where(
            BeautyService.id == service_id,
            _owned(BeautyService, owner_login),
        )
    )
    service = res.scalar_one_or_none()
    if not service:
        raise HTTPException(status_code=404, detail="Serviço não encontrado.")
    return service


def _appointment_read(row: BeautyAppointment) -> BeautyAppointmentRead:
    return BeautyAppointmentRead(
        id=row.id,
        client_name=row.client_name,
        client_phone=row.client_phone,
        client_document=row.client_document,
        professional_id=row.professional_id,
        professional_name=row.professional.name if row.professional else "",
        service_id=row.service_id,
        service_description=row.service.description if row.service else "",
        service_price=row.service.price if row.service else 0.0,
        start_at=row.start_at,
        end_at=row.end_at,
        status=row.status,
        notes=row.notes,
        created_at=row.created_at,
    )


def _payment_read(row: BeautyPayment) -> BeautyPaymentRead:
    return BeautyPaymentRead(
        id=row.id,
        description=row.description,
        category=row.category,
        amount=row.amount,
        paid_at=row.paid_at,
        notes=row.notes,
        created_at=row.created_at,
    )


async def _ensure_no_conflict(
    db: AsyncSession,
    owner_login: str,
    professional_id: int,
    start_at: datetime,
    end_at: datetime,
    ignore_appointment_id: int | None = None,
) -> None:
    conditions = [
        BeautyAppointment.professional_id == professional_id,
        _owned(BeautyAppointment, owner_login),
        BeautyAppointment.status.notin_(["Cancelado", "Faltou"]),
        BeautyAppointment.start_at < end_at,
        BeautyAppointment.end_at > start_at,
    ]
    if ignore_appointment_id is not None:
        conditions.append(BeautyAppointment.id != ignore_appointment_id)

    res = await db.execute(select(BeautyAppointment.id).where(and_(*conditions)).limit(1))
    if res.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Profissional já possui agendamento nesse horário.")


@router.get("/professionals", response_model=list[BeautyProfessionalRead])
async def list_professionals(request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    res = await db.execute(
        select(BeautyProfessional)
        .where(_owned(BeautyProfessional, owner_login))
        .order_by(BeautyProfessional.name.asc())
    )
    return list(res.scalars().all())


@router.post("/professionals", response_model=BeautyProfessionalRead)
async def create_professional(
    payload: BeautyProfessionalCreate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    professional = BeautyProfessional(**payload.model_dump(), owner_login=owner_login)
    db.add(professional)
    await db.commit()
    await db.refresh(professional)
    return professional


@router.put("/professionals/{professional_id}", response_model=BeautyProfessionalRead)
async def update_professional(
    professional_id: int,
    payload: BeautyProfessionalUpdate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    professional = await _get_professional(db, owner_login, professional_id)
    _apply_update(professional, payload)
    await db.commit()
    await db.refresh(professional)
    return professional


@router.delete("/professionals/{professional_id}")
async def delete_professional(
    professional_id: int,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    professional = await _get_professional(db, owner_login, professional_id)
    has_appointment = await db.execute(
        select(BeautyAppointment.id)
        .where(
            BeautyAppointment.professional_id == professional_id,
            _owned(BeautyAppointment, owner_login),
        )
        .limit(1)
    )
    if has_appointment.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Não é possível excluir profissional com agendamentos.")
    await db.delete(professional)
    await db.commit()
    return {"ok": True}


@router.get("/services", response_model=list[BeautyServiceRead])
async def list_services(request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    res = await db.execute(
        select(BeautyService)
        .where(_owned(BeautyService, owner_login))
        .order_by(BeautyService.description.asc())
    )
    return list(res.scalars().all())


@router.post("/services", response_model=BeautyServiceRead)
async def create_service(
    payload: BeautyServiceCreate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    service = BeautyService(**payload.model_dump(), owner_login=owner_login)
    db.add(service)
    await db.commit()
    await db.refresh(service)
    return service


@router.put("/services/{service_id}", response_model=BeautyServiceRead)
async def update_service(
    service_id: int,
    payload: BeautyServiceUpdate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    service = await _get_service(db, owner_login, service_id)
    _apply_update(service, payload)
    await db.commit()
    await db.refresh(service)
    return service


@router.delete("/services/{service_id}")
async def delete_service(service_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    service = await _get_service(db, owner_login, service_id)
    has_appointment = await db.execute(
        select(BeautyAppointment.id)
        .where(
            BeautyAppointment.service_id == service_id,
            _owned(BeautyAppointment, owner_login),
        )
        .limit(1)
    )
    if has_appointment.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Não é possível excluir serviço com agendamentos.")
    await db.delete(service)
    await db.commit()
    return {"ok": True}


@router.get("/payments", response_model=list[BeautyPaymentRead])
async def list_payments(
    request: Request,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    conditions = [_owned(BeautyPayment, owner_login)]
    if start_date:
        conditions.append(BeautyPayment.paid_at >= datetime.combine(start_date, time.min))
    if end_date:
        conditions.append(BeautyPayment.paid_at < datetime.combine(end_date + timedelta(days=1), time.min))

    res = await db.execute(
        select(BeautyPayment)
        .where(and_(*conditions))
        .order_by(BeautyPayment.paid_at.desc(), BeautyPayment.id.desc())
    )
    return [_payment_read(row) for row in res.scalars().all()]


@router.post("/payments", response_model=BeautyPaymentRead)
async def create_payment(
    payload: BeautyPaymentCreate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    payment = BeautyPayment(**payload.model_dump(), owner_login=owner_login)
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return _payment_read(payment)


@router.delete("/payments/{payment_id}")
async def delete_payment(payment_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    res = await db.execute(
        select(BeautyPayment).where(
            BeautyPayment.id == payment_id,
            _owned(BeautyPayment, owner_login),
        )
    )
    payment = res.scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=404, detail="Pagamento não encontrado.")
    await db.delete(payment)
    await db.commit()
    return {"ok": True}


@router.get("/appointments", response_model=list[BeautyAppointmentRead])
async def list_appointments(
    request: Request,
    appointment_date: date | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    if start_date and end_date:
        if end_date < start_date:
            raise HTTPException(status_code=400, detail="Data final deve ser maior ou igual à data inicial.")
        start = datetime.combine(start_date, time.min)
        end = datetime.combine(end_date + timedelta(days=1), time.min)
    else:
        selected_date = appointment_date or date.today()
        start = datetime.combine(selected_date, time.min)
        end = start + timedelta(days=1)

    res = await db.execute(
        select(BeautyAppointment)
        .options(selectinload(BeautyAppointment.professional), selectinload(BeautyAppointment.service))
        .where(
            _owned(BeautyAppointment, owner_login),
            BeautyAppointment.start_at >= start,
            BeautyAppointment.start_at < end,
        )
        .order_by(BeautyAppointment.start_at.asc())
    )
    return [_appointment_read(row) for row in res.scalars().all()]


@router.post("/appointments", response_model=BeautyAppointmentRead)
async def create_appointment(
    payload: BeautyAppointmentCreate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    status = _validate_status(payload.status)
    service = await _get_service(db, owner_login, payload.service_id)
    await _get_professional(db, owner_login, payload.professional_id)
    end_at = payload.end_at or (payload.start_at + timedelta(minutes=service.duration_minutes))
    if end_at <= payload.start_at:
        raise HTTPException(status_code=400, detail="Hora fim deve ser maior que hora início.")

    await _ensure_no_conflict(db, owner_login, payload.professional_id, payload.start_at, end_at)
    appointment = BeautyAppointment(
        client_name=payload.client_name,
        client_phone=payload.client_phone,
        client_document=payload.client_document,
        professional_id=payload.professional_id,
        service_id=payload.service_id,
        start_at=payload.start_at,
        end_at=end_at,
        status=status,
        notes=payload.notes,
        owner_login=owner_login,
    )
    db.add(appointment)
    await db.commit()
    await db.refresh(appointment)
    res = await db.execute(
        select(BeautyAppointment)
        .options(selectinload(BeautyAppointment.professional), selectinload(BeautyAppointment.service))
        .where(BeautyAppointment.id == appointment.id)
    )
    return _appointment_read(res.scalar_one())


@router.put("/appointments/{appointment_id}", response_model=BeautyAppointmentRead)
async def update_appointment(
    appointment_id: int,
    payload: BeautyAppointmentUpdate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    res = await db.execute(
        select(BeautyAppointment)
        .options(selectinload(BeautyAppointment.professional), selectinload(BeautyAppointment.service))
        .where(BeautyAppointment.id == appointment_id, _owned(BeautyAppointment, owner_login))
    )
    appointment = res.scalar_one_or_none()
    if not appointment:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    values = payload.model_dump(exclude_unset=True)
    professional_id = int(values.get("professional_id", appointment.professional_id))
    service_id = int(values.get("service_id", appointment.service_id))
    service = await _get_service(db, owner_login, service_id)
    await _get_professional(db, owner_login, professional_id)

    start_at = values.get("start_at", appointment.start_at)
    end_at = values.get("end_at")
    if end_at is None and ("start_at" in values or "service_id" in values):
        end_at = start_at + timedelta(minutes=service.duration_minutes)
    elif end_at is None:
        end_at = appointment.end_at
    if end_at <= start_at:
        raise HTTPException(status_code=400, detail="Hora fim deve ser maior que hora início.")

    if "status" in values:
        values["status"] = _validate_status(values["status"])
    values["professional_id"] = professional_id
    values["service_id"] = service_id
    values["start_at"] = start_at
    values["end_at"] = end_at

    if values.get("status", appointment.status) not in ("Cancelado", "Faltou"):
        await _ensure_no_conflict(db, owner_login, professional_id, start_at, end_at, appointment_id)

    for key, value in values.items():
        setattr(appointment, key, value)

    await db.commit()
    res = await db.execute(
        select(BeautyAppointment)
        .options(selectinload(BeautyAppointment.professional), selectinload(BeautyAppointment.service))
        .where(BeautyAppointment.id == appointment.id)
    )
    return _appointment_read(res.scalar_one())


@router.patch("/appointments/{appointment_id}/status", response_model=BeautyAppointmentRead)
async def update_appointment_status(
    appointment_id: int,
    payload: BeautyAppointmentStatusUpdate,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    status = _validate_status(payload.status)
    res = await db.execute(
        select(BeautyAppointment)
        .options(selectinload(BeautyAppointment.professional), selectinload(BeautyAppointment.service))
        .where(BeautyAppointment.id == appointment_id, _owned(BeautyAppointment, owner_login))
    )
    appointment = res.scalar_one_or_none()
    if not appointment:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    appointment.status = status
    await db.commit()
    await db.refresh(appointment)
    return _appointment_read(appointment)


@router.delete("/appointments/{appointment_id}")
async def delete_appointment(appointment_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    res = await db.execute(
        select(BeautyAppointment).where(
            BeautyAppointment.id == appointment_id,
            _owned(BeautyAppointment, owner_login),
        )
    )
    appointment = res.scalar_one_or_none()
    if not appointment:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    await db.delete(appointment)
    await db.commit()
    return {"ok": True}
