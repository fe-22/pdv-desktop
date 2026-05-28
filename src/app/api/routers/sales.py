from datetime import datetime
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text, or_

from app.api.deps import db_session
from app.api.schemas.sales import SaleCreate, SaleItemExchange
from app.db.models.product import Product
from app.db.models.stock_move import StockMove
from app.db.models.sales import Sale, SaleItem

router = APIRouter(prefix="/sales", tags=["sales"])


def _get_client_login(request: Request) -> str:
    login = (request.headers.get("X-Client-Login") or "").strip()
    if not login:
        raise HTTPException(status_code=401, detail="Sessão inválida para este recurso.")
    return login


def _owned_or_legacy(model, owner_login: str):
    if owner_login.strip().lower() == "visitante":
        return model.owner_login == owner_login
    return or_(model.owner_login == owner_login, model.owner_login.is_(None), model.owner_login == "")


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
    parts = [f"{k}={int(v)}" for k, v in data.items() if k and int(v) > 0]
    return ",".join(parts) if parts else None


def _restore_stock(product: Product, qty: int, size_key: str = "", color_key: str = "") -> None:
    product.stock_qty = int(product.stock_qty or 0) + int(qty)
    if not bool(getattr(product, "has_grade", False)):
        return

    if size_key:
        size_map = _parse_qty_map(getattr(product, "size_qty_map", None))
        size_map[size_key] = int(size_map.get(size_key, 0)) + int(qty)
        product.size_qty_map = _serialize_qty_map(size_map)
    if color_key:
        color_map = _parse_qty_map(getattr(product, "color_qty_map", None))
        color_map[color_key] = int(color_map.get(color_key, 0)) + int(qty)
        product.color_qty_map = _serialize_qty_map(color_map)


def _consume_stock(product: Product, qty: int, size_key: str = "", color_key: str = "") -> None:
    if int(qty) <= 0:
        raise HTTPException(status_code=400, detail="qty inválido")
    if int(product.stock_qty or 0) < int(qty):
        raise HTTPException(status_code=400, detail=f"Estoque insuficiente: {product.name}")

    has_grade = bool(getattr(product, "has_grade", False))
    if has_grade and not size_key and not color_key:
        raise HTTPException(status_code=400, detail=f"Produto com grade exige tamanho/cor: {product.name}")

    if has_grade:
        if size_key:
            size_map = _parse_qty_map(getattr(product, "size_qty_map", None))
            if int(size_map.get(size_key, 0)) < int(qty):
                raise HTTPException(status_code=400, detail=f"Estoque insuficiente no tamanho {size_key}: {product.name}")
            size_map[size_key] = max(0, int(size_map.get(size_key, 0)) - int(qty))
            product.size_qty_map = _serialize_qty_map(size_map)
        if color_key:
            color_map = _parse_qty_map(getattr(product, "color_qty_map", None))
            if int(color_map.get(color_key, 0)) < int(qty):
                raise HTTPException(status_code=400, detail=f"Estoque insuficiente na cor {color_key}: {product.name}")
            color_map[color_key] = max(0, int(color_map.get(color_key, 0)) - int(qty))
            product.color_qty_map = _serialize_qty_map(color_map)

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

    ids = [it.product_id for it in payload.items]
    res = await db.execute(select(Product).where(Product.id.in_(ids), _owned_or_legacy(Product, owner_login)))
    products = res.scalars().all()
    by_id = {p.id: p for p in products}
    grouped: dict[tuple[int, str, str], int] = defaultdict(int)
    for it in payload.items:
        size_key = (it.size or "").strip()
        color_key = (it.color or "").strip()
        grouped[(int(it.product_id), size_key, color_key)] += int(it.qty)

    # valida
    for (product_id, size_key, color_key), qty_sum in grouped.items():
        p = by_id.get(product_id)
        if not p:
            raise HTTPException(status_code=404, detail=f"Produto {product_id} não existe")
        if qty_sum <= 0:
            raise HTTPException(status_code=400, detail="qty inválido")
        if int(p.stock_qty) < int(qty_sum):
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente: {p.name}")
        has_grade = bool(getattr(p, "has_grade", False))
        if has_grade and not size_key and not color_key:
            raise HTTPException(status_code=400, detail=f"Produto com grade exige tamanho/cor: {p.name}")

        if has_grade:
            size_map = _parse_qty_map(getattr(p, "size_qty_map", None))
            color_map = _parse_qty_map(getattr(p, "color_qty_map", None))

            if size_key:
                current_size = int(size_map.get(size_key, 0))
                if current_size < qty_sum:
                    raise HTTPException(status_code=400, detail=f"Estoque insuficiente no tamanho {size_key}: {p.name}")
            if color_key:
                current_color = int(color_map.get(color_key, 0))
                if current_color < qty_sum:
                    raise HTTPException(status_code=400, detail=f"Estoque insuficiente na cor {color_key}: {p.name}")

    now = datetime.utcnow()

    payment = (payload.payment_method or "cash").strip().lower()
    if payment not in {"cash", "pix", "card", "carne"}:
        payment = "cash"

    total_base = 0.0
    for (product_id, _size_key, _color_key), qty_sum in grouped.items():
        total_base += float(by_id[product_id].price or 0.0) * int(qty_sum)
    interest_rate = float(payload.interest_rate or 0.0) if payment == "carne" else 0.0
    sale_total = total_base * (1.0 + (interest_rate / 100.0))

    sale = Sale(created_at=now, payment_method=payment, owner_login=owner_login, total=float(sale_total))
    db.add(sale)
    await db.flush()  # garante sale.id

    for (product_id, size_key, color_key), qty_sum in grouped.items():
        p = by_id[product_id]
        if not (getattr(p, "owner_login", None) or "").strip():
            p.owner_login = owner_login
        p.stock_qty = int(p.stock_qty) - int(qty_sum)

        if bool(getattr(p, "has_grade", False)):
            size_map = _parse_qty_map(getattr(p, "size_qty_map", None))
            color_map = _parse_qty_map(getattr(p, "color_qty_map", None))
            if size_key:
                size_map[size_key] = max(0, int(size_map.get(size_key, 0)) - int(qty_sum))
            if color_key:
                color_map[color_key] = max(0, int(color_map.get(color_key, 0)) - int(qty_sum))
            p.size_qty_map = _serialize_qty_map(size_map)
            p.color_qty_map = _serialize_qty_map(color_map)

        db.add(
            SaleItem(
                sale_id=sale.id,
                product_id=p.id,
                qty=int(qty_sum),
                unit_price=float(p.price or 0.0),
                size=size_key or None,
                color=color_key or None,
            )
        )
        grade_label = ""
        if size_key or color_key:
            grade_label = f" [{size_key or '-'} / {color_key or '-'}]"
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
                "product_name": getattr(product, "name", "") if product is not None else "",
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
                "created_at": sale.created_at.isoformat(sep=" ", timespec="seconds") if sale.created_at else "",
                "payment_method": sale.payment_method,
                "owner_login": sale.owner_login,
                "seller_name": sale.owner_login or "Caixa Principal",
                "total": persisted_total if persisted_total > 0 else computed_total,
                "items": items,
            }
        )
    return out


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
    new_size = (payload.size or "").strip()
    new_color = (payload.color or "").strip()
    now = datetime.utcnow()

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
    item.color = new_color or None

    reason = (payload.reason or "Troca de mercadoria").strip()[:200]
    old_grade = f" [{old_size or '-'} / {old_color or '-'}]" if old_size or old_color else ""
    new_grade = f" [{new_size or '-'} / {new_color or '-'}]" if new_size or new_color else ""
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
