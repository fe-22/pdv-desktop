from datetime import datetime
import secrets
import string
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
_PRODUCT_EXTRA_COLUMNS: Final[set[str]] = {
    "category",
    "brand",
    "collection",
    "attributes",
    "grade",
    "color",
    "has_grade",
    "size_qty_map",
    "color_qty_map",
    "barcode",
    "owner_login",
}
_PRODUCT_COLUMNS_READY = False


def _get_client_login(request: Request) -> str:
    login = (request.headers.get("X-Client-Login") or "").strip()
    if not login:
        raise HTTPException(status_code=401, detail="Sessão inválida para este recurso.")
    return login


async def _generate_unique_sku(db: AsyncSession) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(100):
        sku = "FT-" + "".join(secrets.choice(alphabet) for _ in range(8))
        exists = (
            await db.execute(select(Product.id).where(Product.sku == sku).limit(1))
        ).scalar_one_or_none()
        if exists is None:
            return sku
    return "FT-" + datetime.utcnow().strftime("%Y%m%d%H%M%S%f")


def _owned_or_legacy(owner_login: str):
    if owner_login.strip().lower() == "visitante":
        return Product.owner_login == owner_login
    return or_(Product.owner_login == owner_login, Product.owner_login.is_(None), Product.owner_login == "")


def _parse_qty_map(raw: str | None) -> dict[str, int]:
    out: dict[str, int] = {}
    text_raw = (raw or "").strip()
    if not text_raw:
        return out
    for chunk in text_raw.split(","):
        part = chunk.strip()
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        if not key:
            continue
        try:
            qty = max(0, int(float(value.strip().replace(",", "."))))
        except Exception:
            qty = 0
        out[key] = qty
    return out


def _serialize_qty_map(data: dict[str, int]) -> str | None:
    parts = [f"{key}={max(0, int(qty))}" for key, qty in data.items() if key]
    return ",".join(parts) if parts else None


def _canonical_grade_map(size_qty_map: str | None, color_qty_map: str | None) -> dict[str, int]:
    return _parse_qty_map(size_qty_map) or _parse_qty_map(color_qty_map)


def _normalized_product_grade_fields(payload: ProductCreate | ProductUpdate) -> tuple[int, str | None, str | None]:
    if not bool(payload.has_grade):
        return int(payload.stock_qty or 0), None, None

    grade_map = _canonical_grade_map(payload.size_qty_map, payload.color_qty_map)
    if not grade_map:
        raise HTTPException(status_code=400, detail="Produto com grade exige estoque por cor e tamanho. Ex.: Preto / P=10,Preto / M=8.")
    stock_qty = sum(grade_map.values())
    return stock_qty, _serialize_qty_map(grade_map), None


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
    if "category" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN category VARCHAR(120)")
    if "brand" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN brand VARCHAR(120)")
    if "collection" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN collection VARCHAR(120)")
    if "attributes" not in existing:
        statements.append("ALTER TABLE products ADD COLUMN attributes TEXT")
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
    stock_qty, grade_qty_map, color_qty_map = _normalized_product_grade_fields(payload)
    requested_sku = (payload.sku or "").strip()
    sku = requested_sku or await _generate_unique_sku(db)
    p = Product(
        name=payload.name,
        sku=sku,
        price=payload.price,
        cost_price=payload.cost_price,
        stock_qty=stock_qty,
        min_stock=payload.min_stock,
        type=payload.type,
        ncm_code=payload.ncm_code,
        ipi_rate=payload.ipi_rate,
        icms_rate=payload.icms_rate,
        photo_path=payload.photo_path,
        category=payload.category,
        brand=payload.brand,
        collection=payload.collection,
        attributes=payload.attributes,
        grade=payload.grade,
        color=payload.color,
        has_grade=payload.has_grade,
        size_qty_map=grade_qty_map,
        color_qty_map=color_qty_map,
        barcode=payload.barcode,
        owner_login=owner_login,
    )
    db.add(p)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if not requested_sku:
            for _ in range(10):
                p.sku = await _generate_unique_sku(db)
                db.add(p)
                try:
                    await db.commit()
                    break
                except IntegrityError:
                    await db.rollback()
            else:
                raise HTTPException(status_code=409, detail="Não foi possível gerar um SKU único.")
        else:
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
    stock_qty, grade_qty_map, color_qty_map = _normalized_product_grade_fields(payload)
    p.stock_qty = stock_qty
    p.min_stock = payload.min_stock
    p.type = payload.type
    p.ncm_code = payload.ncm_code
    p.ipi_rate = payload.ipi_rate
    p.icms_rate = payload.icms_rate
    p.photo_path = payload.photo_path
    p.category = payload.category
    p.brand = payload.brand
    p.collection = payload.collection
    p.attributes = payload.attributes
    p.grade = payload.grade
    p.color = payload.color
    p.has_grade = payload.has_grade
    p.size_qty_map = grade_qty_map
    p.color_qty_map = color_qty_map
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
    delta = int(payload.delta)
    grade_key = (payload.grade or "").strip()
    grade_label = ""

    if bool(getattr(p, "has_grade", False)):
        grade_map = _canonical_grade_map(getattr(p, "size_qty_map", None), getattr(p, "color_qty_map", None))
        if not grade_key:
            if len(grade_map) == 1:
                grade_key = next(iter(grade_map))
            else:
                raise HTTPException(status_code=400, detail="Produto com grade exige informar a cor / tamanho no ajuste de estoque.")
        current_qty = int(grade_map.get(grade_key, 0))
        new_qty = current_qty + delta
        if new_qty < 0:
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente em {grade_key}: {p.name}")
        grade_map[grade_key] = new_qty
        p.size_qty_map = _serialize_qty_map(grade_map)
        p.color_qty_map = None
        p.stock_qty = sum(int(qty) for qty in grade_map.values())
        grade_label = f" [{grade_key}]"
    else:
        new_stock = int(p.stock_qty or 0) + delta
        if new_stock < 0:
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente: {p.name}")
        p.stock_qty = new_stock

    db.add(StockMove(
        product_id=p.id,
        delta=delta,
        reason=f"{payload.reason}{grade_label}",
        created_at=datetime.utcnow(),
    ))
    await db.commit()
    return {"ok": True, "stock_qty": p.stock_qty}
