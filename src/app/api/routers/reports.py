from datetime import datetime, timedelta, date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.db.models.product import Product
from app.db.models.stock_move import StockMove
from app.db.models.sales import Sale, SaleItem

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary")
async def summary(db: AsyncSession = Depends(db_session)):
    today = date.today()
    start_today = datetime.combine(today, datetime.min.time())
    total_products = (await db.execute(select(func.count(Product.id)))).scalar_one()
    total_stock = (await db.execute(select(func.coalesce(func.sum(Product.stock_qty), 0)))).scalar_one()
    low_stock = (await db.execute(select(func.count(Product.id)).where(Product.stock_qty <= 5))).scalar_one()
    sales_today_count = (
        await db.execute(select(func.count(Sale.id)).where(Sale.created_at >= start_today))
    ).scalar_one()
    sales_today_total = (
        await db.execute(
            select(func.coalesce(func.sum(Sale.total), 0.0)).where(Sale.created_at >= start_today)
        )
    ).scalar_one()
    quantity_sold_today = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty), 0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(Sale.created_at >= start_today)
        )
    ).scalar_one()
    ticket_average = (float(sales_today_total or 0.0) / int(sales_today_count or 0)) if int(sales_today_count or 0) > 0 else 0.0
    return {
        "total_products": int(total_products),
        "total_stock": int(total_stock),
        "low_stock": int(low_stock),
        "sales_today_count": int(sales_today_count or 0),
        "sales_today_total": float(sales_today_total or 0.0),
        "sales_today_value": float(sales_today_total or 0.0),
        "quantity_sold_today": int(quantity_sold_today or 0),
        "ticket_average": float(ticket_average),
    }


@router.get("/stock_moves_7d")
async def stock_moves_7d(db: AsyncSession = Depends(db_session)):
    # últimos 7 dias incluindo hoje (UTC)
    today = date.today()
    start = today - timedelta(days=6)
    start_dt = datetime.combine(start, datetime.min.time())

    res = await db.execute(
        select(func.date(StockMove.created_at).label("d"), func.coalesce(func.sum(StockMove.delta), 0).label("net"))
        .where(StockMove.created_at >= start_dt)
        .group_by(func.date(StockMove.created_at))
        .order_by(func.date(StockMove.created_at))
    )
    rows = res.all()
    by_day = {r.d: int(r.net) for r in rows}

    series = []
    for i in range(7):
        d = start + timedelta(days=i)
        key = d.isoformat()
        series.append({"day": key, "net": int(by_day.get(key, 0))})

    # UI usa índice 0..6, então só manda net
    return {"series": [{"day": s["day"], "net": s["net"]} for s in series]}


@router.get("/stock_moves_range")
async def stock_moves_range(
    start: str = Query(..., description="YYYY-MM-DD"),
    end: str = Query(..., description="YYYY-MM-DD"),
    db: AsyncSession = Depends(db_session),
):
    start_d = date.fromisoformat(start)
    end_d = date.fromisoformat(end)
    start_dt = datetime.combine(start_d, datetime.min.time())
    end_dt = datetime.combine(end_d + timedelta(days=1), datetime.min.time())  # exclusivo

    res = await db.execute(
        select(StockMove, Product)
        .join(Product, Product.id == StockMove.product_id)
        .where(StockMove.created_at >= start_dt, StockMove.created_at < end_dt)
        .order_by(StockMove.created_at.desc())
        .limit(500)
    )
    items = []
    for sm, p in res.all():
        items.append({
            "created_at": sm.created_at.isoformat(sep=" ", timespec="seconds"),
            "product_id": int(sm.product_id),
            "product_name": p.name,
            "delta": int(sm.delta),
            "reason": sm.reason,
        })
    return {"items": items}


@router.get("/sales_rotation")
async def sales_rotation(
    days: int = Query(30, ge=1, le=365, description="Janela em dias para análise de giro"),
    db: AsyncSession = Depends(db_session),
):
    start_dt = datetime.combine(date.today() - timedelta(days=days - 1), datetime.min.time())

    sold_subq = (
        select(
            SaleItem.product_id.label("product_id"),
            func.coalesce(func.sum(SaleItem.qty), 0).label("qty_sold"),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.created_at >= start_dt)
        .group_by(SaleItem.product_id)
        .subquery()
    )

    top_rows = (
        await db.execute(
            select(
                Product.id,
                Product.name,
                Product.sku,
                Product.stock_qty,
                sold_subq.c.qty_sold,
            )
            .join(sold_subq, sold_subq.c.product_id == Product.id)
            .order_by(sold_subq.c.qty_sold.desc(), Product.name.asc())
            .limit(10)
        )
    ).all()

    stagnant_rows = (
        await db.execute(
            select(
                Product.id,
                Product.name,
                Product.sku,
                Product.stock_qty,
                Product.min_stock,
            )
            .outerjoin(sold_subq, sold_subq.c.product_id == Product.id)
            .where(sold_subq.c.qty_sold.is_(None))
            .order_by(Product.stock_qty.desc(), Product.name.asc())
            .limit(10)
        )
    ).all()

    top_sellers = [
        {
            "product_id": int(r.id),
            "name": r.name,
            "sku": r.sku or "",
            "qty_sold": int(r.qty_sold or 0),
            "stock_qty": int(r.stock_qty or 0),
        }
        for r in top_rows
    ]

    no_movement = [
        {
            "product_id": int(r.id),
            "name": r.name,
            "sku": r.sku or "",
            "stock_qty": int(r.stock_qty or 0),
            "min_stock": int(r.min_stock or 0),
        }
        for r in stagnant_rows
    ]

    return {
        "window_days": int(days),
        "top_sellers": top_sellers,
        "no_movement": no_movement,
    }


@router.get("/home_metrics")
async def home_metrics(db: AsyncSession = Depends(db_session)):
    today = date.today()
    start_today = datetime.combine(today, datetime.min.time())
    start_week = datetime.combine(today - timedelta(days=today.weekday()), datetime.min.time())
    start_prev_week = start_week - timedelta(days=7)

    sales_today_count = (
        await db.execute(select(func.count(Sale.id)).where(Sale.created_at >= start_today))
    ).scalar_one()

    sales_today_total = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty * Product.price), 0.0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(Sale.created_at >= start_today)
        )
    ).scalar_one()

    week_current_total = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty * Product.price), 0.0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(Sale.created_at >= start_week)
        )
    ).scalar_one()

    week_previous_total = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty * Product.price), 0.0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(Sale.created_at >= start_prev_week, Sale.created_at < start_week)
        )
    ).scalar_one()

    inflow_30d = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty * Product.price), 0.0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(Sale.created_at >= datetime.combine(today - timedelta(days=29), datetime.min.time()))
        )
    ).scalar_one()

    outflow_30d = (
        await db.execute(
            select(func.coalesce(func.sum(SaleItem.qty * Product.cost_price), 0.0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(Sale.created_at >= datetime.combine(today - timedelta(days=29), datetime.min.time()))
        )
    ).scalar_one()

    return {
        "sales_today_count": int(sales_today_count or 0),
        "sales_today_total": float(sales_today_total or 0.0),
        "week_current_total": float(week_current_total or 0.0),
        "week_previous_total": float(week_previous_total or 0.0),
        "inflow_30d": float(inflow_30d or 0.0),
        "outflow_30d": float(outflow_30d or 0.0),
    }
