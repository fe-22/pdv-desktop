from datetime import datetime, timezone
from collections import defaultdict
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text, or_

from app.api.deps import db_session
from app.api.schemas.sales import SaleCreate, SaleItemExchange
from app.db.models.product import Product
from app.db.models.stock_move import StockMove
from app.db.models.sales import Sale, SaleItem

router = APIRouter(prefix="/sales", tags=["sales"])
LOCAL_TIMEZONE = ZoneInfo("America/Sao_Paulo")


def _get_client_login(request: Request) -> str:
    login = (request.headers.get("X-Client-Login") or "").strip()
    if not login:
        raise HTTPException(status_code=401, detail="Sessão inválida para este recurso.")
    return login


def _owned_or_legacy(model, owner_login: str):
    if owner_login.strip().lower() == "visitante":
        return model.owner_login == owner_login
    return or_(model.owner_login == owner_login, model.owner_login.is_(None), model.owner_login == "")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _to_local_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        # Sales are persisted in SQLite as UTC without tzinfo.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TIMEZONE)


def _format_local_datetime(value: datetime | None) -> str:
    local_value = _to_local_datetime(value)
    if not local_value:
        return ""
    return local_value.isoformat(sep=" ", timespec="seconds")


def _parse_qty_map(raw: str | None) -> dict[str, int]:
    out: dict[str, int] = {}
    text_raw = (raw or "").strip()
    if not text_raw:
        return out
    for chunk in text_raw.split(","):
        part = chunk.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip()
        if not key:
            continue
        try:
            qty = int(float(v.strip().replace(",", ".")))
        except Exception:
            qty = 0
        out[key] = max(0, qty)
    return out


def _serialize_qty_map(data: dict[str, int]) -> str | None:
    if not data:
        return None
    parts = [f"{k}={max(0, int(v))}" for k, v in data.items() if k]
    return ",".join(parts) if parts else None


def _canonical_grade_map(product: Product) -> dict[str, int]:
    return _parse_qty_map(getattr(product, "size_qty_map", None)) or _parse_qty_map(getattr(product, "color_qty_map", None))


def _restore_stock(product: Product, qty: int, size_key: str = "", color_key: str = "") -> None:
    product.stock_qty = int(product.stock_qty or 0) + int(qty)
    if not bool(getattr(product, "has_grade", False)):
        return

    grade_key = (size_key or color_key or "").strip()
    if grade_key:
        grade_map = _canonical_grade_map(product)
        grade_map[grade_key] = int(grade_map.get(grade_key, 0)) + int(qty)
        product.size_qty_map = _serialize_qty_map(grade_map)
        product.color_qty_map = None


def _consume_stock(product: Product, qty: int, size_key: str = "", color_key: str = "") -> None:
    if int(qty) <= 0:
        raise HTTPException(status_code=400, detail="qty inválido")
    if int(product.stock_qty or 0) < int(qty):
        raise HTTPException(status_code=400, detail=f"Estoque insuficiente: {product.name}")

    has_grade = bool(getattr(product, "has_grade", False))
    grade_key = (size_key or color_key or "").strip()
    if has_grade and not grade_key:
        raise HTTPException(status_code=400, detail=f"Produto com grade exige grade: {product.name}")

    if has_grade:
        grade_map = _canonical_grade_map(product)
        if int(grade_map.get(grade_key, 0)) < int(qty):
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente em {grade_key}: {product.name}")
        grade_map[grade_key] = max(0, int(grade_map.get(grade_key, 0)) - int(qty))
        product.size_qty_map = _serialize_qty_map(grade_map)
        product.color_qty_map = None

    product.stock_qty = int(product.stock_qty or 0) - int(qty)


async def _recalculate_sale_total(db: AsyncSession, sale_id: int) -> float:
    rows = (
        await db.execute(
            select(SaleItem, Product)
            .outerjoin(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.sale_id == sale_id)
        )
    ).all()
    total = 0.0
    for item, product in rows:
        unit_price = float(getattr(item, "unit_price", 0.0) or 0.0)
        if unit_price <= 0 and product is not None:
            unit_price = float(getattr(product, "price", 0.0) or 0.0)
            item.unit_price = unit_price
        total += unit_price * int(item.qty or 0)
    return total


async def _ensure_sale_grade_columns(db: AsyncSession) -> None:
    await db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS customer_purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER,
                customer_id INTEGER,
                customer_name TEXT,
                product_id INTEGER,
                product_name TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                total_value REAL NOT NULL DEFAULT 0,
                purchased_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    res_p = await db.execute(text("PRAGMA table_info(products)"))
    p_cols = {str(r[1]) for r in res_p.fetchall()}
    stmts: list[str] = []
    if "has_grade" not in p_cols:
        stmts.append("ALTER TABLE products ADD COLUMN has_grade BOOLEAN NOT NULL DEFAULT 0")
    if "size_qty_map" not in p_cols:
        stmts.append("ALTER TABLE products ADD COLUMN size_qty_map TEXT")
    if "color_qty_map" not in p_cols:
        stmts.append("ALTER TABLE products ADD COLUMN color_qty_map TEXT")
    if "owner_login" not in p_cols:
        stmts.append("ALTER TABLE products ADD COLUMN owner_login VARCHAR(120)")

    res_si = await db.execute(text("PRAGMA table_info(sale_items)"))
    si_cols = {str(r[1]) for r in res_si.fetchall()}
    if "size" not in si_cols:
        stmts.append("ALTER TABLE sale_items ADD COLUMN size VARCHAR(40)")
    if "color" not in si_cols:
        stmts.append("ALTER TABLE sale_items ADD COLUMN color VARCHAR(40)")
    if "unit_price" not in si_cols:
        stmts.append("ALTER TABLE sale_items ADD COLUMN unit_price REAL DEFAULT 0")
    if "product_name" not in si_cols:
        stmts.append("ALTER TABLE sale_items ADD COLUMN product_name VARCHAR(200)")

    res_s = await db.execute(text("PRAGMA table_info(sales)"))
    s_cols = {str(r[1]) for r in res_s.fetchall()}
    if "total" not in s_cols:
        stmts.append("ALTER TABLE sales ADD COLUMN total REAL DEFAULT 0")
    if "owner_login" not in s_cols:
        stmts.append("ALTER TABLE sales ADD COLUMN owner_login VARCHAR(120)")

    for stmt in stmts:
        await db.execute(text(stmt))
    if stmts:
        await db.commit()


@router.post("")
async def create_sale(payload: SaleCreate, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_sale_grade_columns(db)
    if not payload.items:
        raise HTTPException(status_code=400, detail="items vazio")

    ids = [int(it.product_id) for it in payload.items if int(it.product_id or 0) > 0]
    products = []
    if ids:
        res = await db.execute(select(Product).where(Product.id.in_(ids), _owned_or_legacy(Product, owner_login)))
        products = res.scalars().all()
    by_id = {p.id: p for p in products}
    grouped: dict[tuple[int, str, str, float, str], int] = defaultdict(int)
    for it in payload.items:
        grade_key = (it.size or it.color or "").strip()
        product_id = int(it.product_id or 0)
        if product_id <= 0:
            name = (it.product_name or "Produto avulso").strip()[:200] or "Produto avulso"
            unit_price = round(float(it.unit_price or 0.0), 2)
            grouped[(0, "", "", unit_price, name)] += int(it.qty)
        else:
            grouped[(product_id, grade_key, "", 0.0, "")] += int(it.qty)

    # valida
    for (product_id, size_key, color_key, unit_price, product_name), qty_sum in grouped.items():
        if product_id <= 0:
            if qty_sum <= 0:
                raise HTTPException(status_code=400, detail="qty inválido")
            if unit_price <= 0:
                raise HTTPException(status_code=400, detail=f"Preço inválido para item avulso: {product_name}")
            continue
        p = by_id.get(product_id)
        if not p:
            raise HTTPException(status_code=404, detail=f"Produto {product_id} não existe")
        if qty_sum <= 0:
            raise HTTPException(status_code=400, detail="qty inválido")
        if int(p.stock_qty) < int(qty_sum):
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente: {p.name}")
        has_grade = bool(getattr(p, "has_grade", False))
        grade_key = (size_key or color_key or "").strip()
        if has_grade and not grade_key:
            raise HTTPException(status_code=400, detail=f"Produto com grade exige grade: {p.name}")

        if has_grade:
            grade_map = _canonical_grade_map(p)
            current_grade = int(grade_map.get(grade_key, 0))
            if current_grade < qty_sum:
                raise HTTPException(status_code=400, detail=f"Estoque insuficiente em {grade_key}: {p.name}")

    now = _utc_now_naive()

    payment = (payload.payment_method or "cash").strip().lower()
    if payment not in {"cash", "pix", "card", "carne", "credit", "gift_card"}:
        payment = "cash"

    total_base = 0.0
    for (product_id, _size_key, _color_key, unit_price, _product_name), qty_sum in grouped.items():
        if product_id <= 0:
            total_base += float(unit_price or 0.0) * int(qty_sum)
        else:
            total_base += float(by_id[product_id].price or 0.0) * int(qty_sum)
    interest_rate = float(payload.interest_rate or 0.0) if payment == "carne" else 0.0
    sale_total = total_base * (1.0 + (interest_rate / 100.0))

    sale = Sale(created_at=now, payment_method=payment, owner_login=owner_login, total=float(sale_total))
    db.add(sale)
    await db.flush()  # garante sale.id

    for (product_id, size_key, color_key, unit_price, product_name), qty_sum in grouped.items():
        if product_id <= 0:
            db.add(
                SaleItem(
                    sale_id=sale.id,
                    product_id=0,
                    product_name=product_name or "Produto avulso",
                    qty=int(qty_sum),
                    unit_price=float(unit_price or 0.0),
                    size=None,
                    color=None,
                )
            )
            continue
        p = by_id[product_id]
        if not (getattr(p, "owner_login", None) or "").strip():
            p.owner_login = owner_login
        p.stock_qty = int(p.stock_qty) - int(qty_sum)

        if bool(getattr(p, "has_grade", False)):
            grade_key = (size_key or color_key or "").strip()
            grade_map = _canonical_grade_map(p)
            if grade_key:
                grade_map[grade_key] = max(0, int(grade_map.get(grade_key, 0)) - int(qty_sum))
            p.size_qty_map = _serialize_qty_map(grade_map)
            p.color_qty_map = None

        db.add(
            SaleItem(
                sale_id=sale.id,
                product_id=p.id,
                product_name=p.name,
                qty=int(qty_sum),
                unit_price=float(p.price or 0.0),
                size=size_key or None,
                color=None,
            )
        )
        grade_label = ""
        if size_key or color_key:
            grade_label = f" [{size_key or color_key}]"
        db.add(StockMove(product_id=p.id, delta=-int(qty_sum), reason=f"VENDA #{sale.id}{grade_label}", created_at=now))

    await db.commit()
    return {"id": sale.id}

# --- NOVO ENDPOINT: LISTAGEM DE VENDAS ---
# Isso resolve o erro 405 Method Not Allowed
@router.get("")
async def list_sales(request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_sale_grade_columns(db)
    """Retorna o histórico de todas as vendas"""
    result = await db.execute(select(Sale).where(_owned_or_legacy(Sale, owner_login)).order_by(Sale.created_at.desc()))
    sales = list(result.scalars().all())
    if not sales:
        return []

    sale_ids = [int(s.id) for s in sales]
    item_rows = (
        await db.execute(
            select(SaleItem, Product)
            .outerjoin(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.sale_id.in_(sale_ids))
        )
    ).all()

    by_sale: dict[int, list[dict]] = defaultdict(list)
    for item, product in item_rows:
        unit_price = float(getattr(item, "unit_price", 0.0) or 0.0)
        if unit_price <= 0 and product is not None:
            unit_price = float(getattr(product, "price", 0.0) or 0.0)
        by_sale[int(item.sale_id)].append(
            {
                "id": int(item.id),
                "product_id": int(item.product_id),
                "product_name": (
                    getattr(product, "name", "")
                    if product is not None
                    else (getattr(item, "product_name", "") or "Produto avulso")
                ),
                "qty": int(item.qty),
                "unit_price": unit_price,
                "subtotal": unit_price * int(item.qty),
                "size": item.size,
                "color": item.color,
            }
        )

    out = []
    for sale in sales:
        items = by_sale.get(int(sale.id), [])
        persisted_total = float(getattr(sale, "total", 0.0) or 0.0)
        computed_total = sum(float(i["subtotal"]) for i in items)
        out.append(
            {
                "id": int(sale.id),
                "created_at": _format_local_datetime(sale.created_at),
                "payment_method": sale.payment_method,
                "owner_login": sale.owner_login,
                "seller_name": sale.owner_login or "Caixa Principal",
                "total": persisted_total if persisted_total > 0 else computed_total,
                "items": items,
            }
        )
    return out


@router.delete("/{sale_id}")
async def delete_sale(sale_id: int, request: Request, db: AsyncSession = Depends(db_session)):
    owner_login = _get_client_login(request)
    await _ensure_sale_grade_columns(db)
    sale = (
        await db.execute(select(Sale).where(Sale.id == sale_id, _owned_or_legacy(Sale, owner_login)))
    ).scalar_one_or_none()
    if not sale:
        raise HTTPException(status_code=404, detail="Venda não encontrada")
    if not (getattr(sale, "owner_login", None) or "").strip():
        sale.owner_login = owner_login

    rows = (
        await db.execute(
            select(SaleItem, Product)
            .outerjoin(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.sale_id == sale_id)
        )
    ).all()
    now = _utc_now_naive()
    for item, product in rows:
        if product is None:
            continue
        if not (getattr(product, "owner_login", None) or "").strip():
            product.owner_login = owner_login
        qty = int(item.qty or 0)
        _restore_stock(product, qty, item.size or "", item.color or "")
        grade_key = (item.size or item.color or "").strip()
        grade_label = f" [{grade_key}]" if grade_key else ""
        db.add(StockMove(product_id=product.id, delta=qty, reason=f"CANCELAMENTO VENDA #{sale_id}{grade_label}", created_at=now))

    await db.execute(
        text(
            """
            UPDATE financial_receivables
               SET status = 'canceled'
             WHERE sale_id = :sale_id
               AND LOWER(COALESCE(status, 'open')) NOT IN (
                    'paid', 'paga', 'pago', 'recebida', 'recebido', 'received',
                    'baixada', 'baixado', 'quitada', 'quitado', 'liquidada', 'liquidado'
               )
            """
        ),
        {"sale_id": int(sale_id)},
    )
    await db.delete(sale)
    await db.commit()
    return {"ok": True, "id": int(sale_id)}


@router.post("/{sale_id}/items/{sale_item_id}/exchange")
async def exchange_sale_item(
    sale_id: int,
    sale_item_id: int,
    payload: SaleItemExchange,
    request: Request,
    db: AsyncSession = Depends(db_session),
):
    owner_login = _get_client_login(request)
    await _ensure_sale_grade_columns(db)

    sale = (
        await db.execute(select(Sale).where(Sale.id == sale_id, _owned_or_legacy(Sale, owner_login)))
    ).scalar_one_or_none()
    if not sale:
        raise HTTPException(status_code=404, detail="Venda não encontrada")
    if not (getattr(sale, "owner_login", None) or "").strip():
        sale.owner_login = owner_login

    item = (
        await db.execute(select(SaleItem).where(SaleItem.id == sale_item_id, SaleItem.sale_id == sale_id))
    ).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Item da venda não encontrado")

    old_product = (await db.execute(select(Product).where(Product.id == item.product_id))).scalar_one_or_none()
    new_product = (
        await db.execute(
            select(Product).where(Product.id == payload.new_product_id, _owned_or_legacy(Product, owner_login))
        )
    ).scalar_one_or_none()
    if not old_product or not new_product:
        raise HTTPException(status_code=404, detail="Produto da troca não encontrado")

    old_qty = int(item.qty or 0)
    old_size = (item.size or "").strip()
    old_color = (item.color or "").strip()
    new_qty = int(payload.qty)
    new_size = (payload.size or payload.color or "").strip()
    new_color = ""
    now = _utc_now_naive()

    if not (getattr(old_product, "owner_login", None) or "").strip():
        old_product.owner_login = owner_login
    if not (getattr(new_product, "owner_login", None) or "").strip():
        new_product.owner_login = owner_login

    _restore_stock(old_product, old_qty, old_size, old_color)
    _consume_stock(new_product, new_qty, new_size, new_color)

    item.product_id = int(new_product.id)
    item.qty = new_qty
    item.unit_price = float(new_product.price or 0.0)
    item.size = new_size or None
    item.color = None

    reason = (payload.reason or "Troca de mercadoria").strip()[:200]
    old_grade_key = old_size or old_color
    old_grade = f" [{old_grade_key}]" if old_grade_key else ""
    new_grade = f" [{new_size}]" if new_size else ""
    db.add(StockMove(product_id=old_product.id, delta=old_qty, reason=f"{reason} - devolução venda #{sale_id}{old_grade}", created_at=now))
    db.add(StockMove(product_id=new_product.id, delta=-new_qty, reason=f"{reason} - novo item venda #{sale_id}{new_grade}", created_at=now))

    await db.flush()
    sale.total = await _recalculate_sale_total(db, sale_id)

    await db.execute(
        text(
            """
            UPDATE customer_purchases
               SET product_id = :new_product_id,
                   product_name = :product_name,
                   qty = :qty,
                   total_value = :total_value
             WHERE id = (
                SELECT id
                  FROM customer_purchases
                 WHERE sale_id = :sale_id
                   AND product_id = :old_product_id
                 ORDER BY id
                 LIMIT 1
             )
            """
        ),
        {
            "new_product_id": int(new_product.id),
            "product_name": new_product.name,
            "qty": new_qty,
            "total_value": float(new_product.price or 0.0) * new_qty,
            "sale_id": int(sale_id),
            "old_product_id": int(old_product.id),
        },
    )

    await db.commit()
    return {
        "ok": True,
        "sale_id": int(sale_id),
        "sale_item_id": int(sale_item_id),
        "total": float(sale.total or 0.0),
    }
