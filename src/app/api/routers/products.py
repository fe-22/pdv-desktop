from datetime import datetime
from typing import Final

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from app.api.deps import db_session
from app.api.schemas.product import ProductCreate, ProductRead, ProductUpdate, StockAdjust
from app.db.models.product import Product
from app.db.models.stock_move import StockMove

router = APIRouter(prefix="/products", tags=["products"])
_PRODUCT_EXTRA_COLUMNS: Final[set[str]] = {"grade", "color", "has_grade", "size_qty_map", "color_qty_map", "barcode", "owner_login"}
_PRODUCT_COLUMNS_READY = False


def _get_client_login(request: Request) -> str:
    login = (request.headers.get("X-Client-Login") or "").strip()
    if not login:
        raise HTTPException(status_code=401, detail="Sessão inválida para este recurso.")
    return login


def _owned_or_legacy(owner_login: str):
    if owner_login.strip().lower() == "visitante":
        return Product.owner_login == owner_login
    return or_(Product.owner_login == owner_login, Product.owner_login.is_(None), Product.owner_login == "")


async def _ensure_product_extra_columns(db: AsyncSession) -> None:
    global _PRODUCT_COLUMNS_READY
    if _PRODUCT_COLUMNS_READY:
        return

    res = await db.execute(text("PRAGMA table_info(products)"))
    existing = {str(row[1]) for row in res.fetchall()}

    statements: list[str] = []
    if "grade" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN grade VARCHAR(120)")
    if "color" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN color VARCHAR(60)")
    if "has_grade" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN has_grade BOOLEAN NOT NULL DEFAULT 0")
    if "size_qty_map" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN size_qty_map TEXT")
    if "color_qty_map" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN color_qty_map TEXT")
    if "barcode" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN barcode VARCHAR(60)")
    if "owner_login" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN owner_login VARCHAR(120)")

    for stmt in statements:
        await db.execute(text(stmt))

    if statements:
        await db.commit()

    _PRODUCT_COLUMNS_READY = True


@router.post("", response_model=ProductRead)
async def create_product(payload: ProductCreate, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    p = Product(
        name=payload.name,
        sku=payload.sku,
        price=payload.price,
        cost_price=payload.cost_price,
        stock_qty=payload.stock_qty,
        min_stock=payload.min_stock,
        type=payload.type,
        ncm_code=payload.ncm_code,
        ipi_rate=payload.ipi_rate,
        icms_rate=payload.icms_rate,
        photo_path=payload.photo_path,
        grade=payload.grade,
        color=payload.color,
        has_grade=payload.has_grade,
        size_qty_map=payload.size_qty_map,
        color_qty_map=payload.color_qty_map,
        barcode=payload.barcode,
        owner_login=owner_login,
    )
    db.add(p)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="SKU já cadastrado para outro produto.")
    await db.refresh(p)
    return p


@router.get("", response_model=list[ProductRead])
async def list_products(request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    res = await db.execute(select(Product).where(_owned_or_legacy(owner_login)).order_by(Product.id.desc()))
    products = list(res.scalars().all())
    claimed = False
    for p in products:
        if not (getattr(p, "owner_login", None) or "").strip():
            p.owner_login = owner_login
            claimed = True
    if claimed:
        await db.commit()
    return products


@router.get("/{product_id}", response_model=ProductRead)
async def get_product(product_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    res = await db.execute(select(Product).where(Product.id == product_id, _owned_or_legacy(owner_login)))
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")
    return p


@router.put("/{product_id}", response_model=ProductRead)
async def update_product(product_id: int, payload: ProductUpdate, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    res = await db.execute(select(Product).where(Product.id == product_id, _owned_or_legacy(owner_login)))
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    if not (getattr(p, "owner_login", None) or "").strip():
        p.owner_login = owner_login
    p.name = payload.name
    p.sku = payload.sku
    p.price = payload.price
    p.cost_price = payload.cost_price
    p.stock_qty = payload.stock_qty
    p.min_stock = payload.min_stock
    p.type = payload.type
    p.ncm_code = payload.ncm_code
    p.ipi_rate = payload.ipi_rate
    p.icms_rate = payload.icms_rate
    p.photo_path = payload.photo_path
    p.grade = payload.grade
    p.color = payload.color
    p.has_grade = payload.has_grade
    p.size_qty_map = payload.size_qty_map
    p.color_qty_map = payload.color_qty_map
    p.barcode = payload.barcode
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="SKU já cadastrado para outro produto.")
    await db.refresh(p)
    return p


@router.delete("/{product_id}")
async def delete_product(product_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    res = await db.execute(select(Product).where(Product.id == product_id, _owned_or_legacy(owner_login)))
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    await db.delete(p)
    await db.commit()
    return {"ok": True}


@router.post("/{product_id}/stock")
async def adjust_stock(product_id: int, payload: StockAdjust, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_product_extra_columns(db)
    res = await db.execute(select(Product).where(Product.id == product_id, _owned_or_legacy(owner_login)))
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    if not (getattr(p, "owner_login", None) or "").strip():
        p.owner_login = owner_login
    p.stock_qty = int(p.stock_qty) + int(payload.delta)

    db.add(StockMove(
        product_id=p.id,
        delta=int(payload.delta),
        reason=payload.reason,
        created_at=datetime.utcnow(),
    ))
    await db.commit()
    return {"ok": True, "stock_qty": p.stock_qty}
