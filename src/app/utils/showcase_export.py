from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SHOWCASE_SCHEMA = "fthec.virtual_showcase.catalog.v1"


def safe_slug(value: str, fallback: str = "produto") -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text or fallback


def _parse_qty_map(raw: str | None) -> dict[str, int]:
    out: dict[str, int] = {}
    text = (raw or "").strip()
    if not text:
        return out
    for chunk in text.split(","):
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


def _float_or_zero(value: Any) -> float:
    try:
        if isinstance(value, str):
            value = value.replace("R$", "").strip().replace(".", "").replace(",", ".")
        return float(value or 0)
    except Exception:
        return 0.0


def _int_or_zero(value: Any) -> int:
    try:
        return int(float(str(value or 0).replace(",", ".")))
    except Exception:
        return 0


def _text(value: Any) -> str:
    return str(value or "").strip()


def normalize_product_for_showcase(product: dict[str, Any]) -> dict[str, Any]:
    """Mapeia o produto interno para um contrato seguro para publicação."""
    grade_map = _parse_qty_map(product.get("size_qty_map") or product.get("color_qty_map"))
    variants = [
        {
            "name": key,
            "stock_qty": qty,
        }
        for key, qty in grade_map.items()
    ]
    status = _text(product.get("status") or "Ativo")
    image_path = _text(product.get("photo_path"))

    return {
        "id": product.get("id"),
        "code": _text(product.get("sku") or product.get("reference") or product.get("id")),
        "sku": _text(product.get("sku")),
        "barcode": _text(product.get("barcode")),
        "name": _text(product.get("name")),
        "short_description": _text(product.get("short_description")),
        "description": _text(product.get("full_description") or product.get("description")),
        "category": _text(product.get("category")),
        "subcategory": _text(product.get("subcategory")),
        "brand": _text(product.get("brand")),
        "model": _text(product.get("model")),
        "gender": _text(product.get("gender")),
        "type": _text(product.get("type")),
        "color": _text(product.get("color")),
        "size": _text(product.get("size") or product.get("grade")),
        "collection": _text(product.get("collection")),
        "reference": _text(product.get("reference") or product.get("sku")),
        "material": _text(product.get("material")),
        "unit": _text(product.get("unit") or "UN"),
        "price": round(_float_or_zero(product.get("price")), 2),
        "stock_qty": _int_or_zero(product.get("stock_qty")),
        "controls_stock": bool(product.get("controls_stock", True)),
        "is_resale": bool(product.get("is_resale", True)),
        "status": status,
        "published": status.lower() == "ativo",
        "photo": image_path,
        "images": [image_path] if image_path else [],
        "variants": variants,
    }


def build_showcase_catalog(products: list[dict[str, Any]], *, catalog_name: str = "Vitrine FTHEC") -> dict[str, Any]:
    normalized = [normalize_product_for_showcase(product) for product in products]
    return {
        "schema": SHOWCASE_SCHEMA,
        "catalog_name": catalog_name,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "total_products": len(normalized),
        "products": normalized,
    }


def _with_default_suffix(path: Path, suffix: str) -> Path:
    if path.suffix:
        return path
    return path.with_suffix(suffix)


def _format_decimal(value: Any, decimals: int = 2) -> str:
    number = _float_or_zero(value)
    text = f"{number:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _format_money(value: Any) -> str:
    return f"R$ {_format_decimal(value, 2)}"


def _format_percent(value: Any) -> str:
    return f"{_format_decimal(value, 2)}%"


def _not_informed(value: Any) -> str:
    text = _text(value)
    return text if text else "Nao informado"


def _split_variant_key(key: str) -> tuple[str, str]:
    text = (key or "").strip()
    if " / " in text:
        color, size = text.split(" / ", 1)
        return color.strip(), size.strip()
    if "|" in text:
        color, size = text.split("|", 1)
        return color.strip(), size.strip()
    return "", text


def _variant_summary(product: dict[str, Any]) -> str:
    grade_map = _parse_qty_map(product.get("size_qty_map") or product.get("color_qty_map"))
    if not grade_map:
        return _not_informed(product.get("grade") or product.get("size"))
    parts = [f"{name}: {qty}" for name, qty in list(grade_map.items())[:5]]
    if len(grade_map) > 5:
        parts.append(f"+{len(grade_map) - 5}")
    return " | ".join(parts)


def _first_variant_color(product: dict[str, Any]) -> str:
    color = _text(product.get("color"))
    if color:
        return color
    grade_map = _parse_qty_map(product.get("size_qty_map") or product.get("color_qty_map"))
    for key in grade_map:
        variant_color, _ = _split_variant_key(key)
        if variant_color:
            return variant_color
    return ""


def _first_variant_size(product: dict[str, Any]) -> str:
    size = _text(product.get("size") or product.get("grade"))
    if size:
        return size
    grade_map = _parse_qty_map(product.get("size_qty_map") or product.get("color_qty_map"))
    if len(grade_map) > 1:
        return f"Grade com {len(grade_map)} variacoes"
    for key in grade_map:
        _, variant_size = _split_variant_key(key)
        return variant_size or key
    return ""


def _calc_markup(product: dict[str, Any]) -> float:
    cost = _float_or_zero(product.get("cost_price"))
    price = _float_or_zero(product.get("price"))
    if cost <= 0:
        return 0.0
    return ((price - cost) / cost) * 100.0


def _calc_margin(product: dict[str, Any]) -> float:
    price = _float_or_zero(product.get("price"))
    cost = _float_or_zero(product.get("cost_price"))
    if price <= 0:
        return 0.0
    return ((price - cost) / price) * 100.0


def _collect_product_images(product: dict[str, Any]) -> list[Path]:
    raw_paths: list[Any] = []
    if product.get("photo_path"):
        raw_paths.append(product.get("photo_path"))
    if isinstance(product.get("images"), list):
        raw_paths.extend(product.get("images") or [])

    images: list[Path] = []
    seen: set[str] = set()
    for raw in raw_paths:
        path_text = _text(raw)
        if not path_text:
            continue
        path = Path(path_text)
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            images.append(path)
    return images


def _wrap_pdf_text(text: str, max_width: float, font_name: str, font_size: float) -> list[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    value = _not_informed(text)
    lines: list[str] = []
    for paragraph in value.splitlines() or [value]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if stringWidth(candidate, font_name, font_size) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _draw_text_lines(canvas_obj, text: str, x: float, y: float, max_width: float, *, font_name: str, font_size: float, max_lines: int = 1, leading: float | None = None) -> None:
    leading = leading or font_size + 2
    lines = _wrap_pdf_text(text, max_width, font_name, font_size)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if lines:
            lines[-1] = lines[-1].rstrip(". ") + "..."
    canvas_obj.setFont(font_name, font_size)
    for index, line in enumerate(lines):
        canvas_obj.drawString(x, y - (index * leading), line)


def _draw_round_rect(canvas_obj, x: float, y: float, width: float, height: float, *, fill_color, stroke_color=None, radius: float = 8, stroke: int = 1) -> None:
    canvas_obj.setFillColor(fill_color)
    if stroke_color is not None:
        canvas_obj.setStrokeColor(stroke_color)
    canvas_obj.roundRect(x, y, width, height, radius, fill=1, stroke=stroke)


def _draw_field(canvas_obj, x: float, y: float, width: float, label: str, value: Any, *, height: float = 30, max_lines: int = 1, required: bool = False) -> None:
    from reportlab.lib import colors

    label_color = colors.HexColor("#111827")
    box_fill = colors.HexColor("#ffffff")
    box_stroke = colors.HexColor("#d8dee8")
    muted = colors.HexColor("#6b7280")
    required_color = colors.HexColor("#dc2626")

    label_text = f"{label} *" if required else label
    canvas_obj.setFillColor(label_color)
    canvas_obj.setFont("Helvetica-Bold", 6.6)
    canvas_obj.drawString(x, y + height - 7, label_text)
    if required:
        canvas_obj.setFillColor(required_color)
        canvas_obj.circle(x + canvas_obj.stringWidth(label, "Helvetica-Bold", 6.6) + 5, y + height - 5, 1.1, fill=1, stroke=0)

    box_h = height - 11
    _draw_round_rect(canvas_obj, x, y, width, box_h, fill_color=box_fill, stroke_color=box_stroke, radius=3.5)
    value_text = _not_informed(value)
    canvas_obj.setFillColor(label_color if value_text != "Nao informado" else muted)
    _draw_text_lines(
        canvas_obj,
        value_text,
        x + 6,
        y + box_h - 8,
        width - 12,
        font_name="Helvetica",
        font_size=7.2,
        max_lines=max_lines,
        leading=8.4,
    )


def _draw_image_fit(canvas_obj, image_path: Path, x: float, y: float, width: float, height: float) -> bool:
    from reportlab.lib.utils import ImageReader

    try:
        image = ImageReader(str(image_path))
        img_w, img_h = image.getSize()
        if img_w <= 0 or img_h <= 0:
            return False
        scale = min(width / img_w, height / img_h)
        draw_w = img_w * scale
        draw_h = img_h * scale
        draw_x = x + (width - draw_w) / 2
        draw_y = y + (height - draw_h) / 2
        canvas_obj.drawImage(image, draw_x, draw_y, draw_w, draw_h, preserveAspectRatio=True, mask="auto")
        return True
    except Exception:
        return False


def _draw_product_showcase_page(canvas_obj, product: dict[str, Any], *, page_number: int, total_pages: int, catalog_name: str) -> int:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape

    page_w, page_h = landscape(A4)
    image_paths = _collect_product_images(product)
    image_count = len(image_paths)

    canvas_obj.setFillColor(colors.HexColor("#f8fafc"))
    canvas_obj.rect(0, 0, page_w, page_h, fill=1, stroke=0)

    sidebar_w = 118
    canvas_obj.setFillColor(colors.HexColor("#0f172a"))
    canvas_obj.rect(0, 0, sidebar_w, page_h, fill=1, stroke=0)
    canvas_obj.setFillColor(colors.HexColor("#ffffff"))
    canvas_obj.setFont("Helvetica-Bold", 14)
    canvas_obj.drawString(18, page_h - 34, "FTHEC ERP")
    canvas_obj.setFont("Helvetica", 7.5)
    canvas_obj.drawString(18, page_h - 46, "Enterprise")

    nav_y = page_h - 92
    for label in ["Dashboard", "Cadastros", "Produtos", "Estoque", "Vendas", "Relatorios"]:
        active = label == "Produtos"
        if active:
            _draw_round_rect(
                canvas_obj,
                12,
                nav_y - 5,
                sidebar_w - 24,
                24,
                fill_color=colors.HexColor("#1e3a5f"),
                stroke_color=colors.HexColor("#1e3a5f"),
                radius=5,
                stroke=0,
            )
        canvas_obj.setFillColor(colors.HexColor("#dbeafe") if active else colors.HexColor("#cbd5e1"))
        canvas_obj.setFont("Helvetica-Bold" if active else "Helvetica", 7.6)
        canvas_obj.drawString(23, nav_y + 2, label)
        nav_y -= 31

    main_x = sidebar_w + 18
    main_w = page_w - main_x - 18
    content_top = page_h - 72

    canvas_obj.setFillColor(colors.HexColor("#0f172a"))
    canvas_obj.setFont("Helvetica-Bold", 15)
    canvas_obj.drawString(main_x, page_h - 34, "Cadastro de Produto")
    canvas_obj.setFillColor(colors.HexColor("#64748b"))
    canvas_obj.setFont("Helvetica", 7.5)
    canvas_obj.drawRightString(page_w - 22, page_h - 34, f"{catalog_name} | pagina {page_number}/{total_pages}")

    left_x = main_x
    left_w = 242
    gap = 16
    right_x = left_x + left_w + gap
    right_w = main_x + main_w - right_x

    card_fill = colors.HexColor("#ffffff")
    card_border = colors.HexColor("#e2e8f0")
    primary = colors.HexColor("#0f4fb3")
    text_dark = colors.HexColor("#0f172a")
    muted = colors.HexColor("#64748b")

    # Foto principal
    image_h = 302
    _draw_round_rect(canvas_obj, left_x, content_top - image_h, left_w, image_h, fill_color=card_fill, stroke_color=card_border, radius=5)
    if image_paths:
        _draw_image_fit(canvas_obj, image_paths[0], left_x + 8, content_top - image_h + 8, left_w - 16, image_h - 16)
    else:
        canvas_obj.setFillColor(colors.HexColor("#eef2f7"))
        canvas_obj.roundRect(left_x + 8, content_top - image_h + 8, left_w - 16, image_h - 16, 4, fill=1, stroke=0)
        canvas_obj.setFillColor(muted)
        canvas_obj.setFont("Helvetica-Bold", 11)
        canvas_obj.drawCentredString(left_x + left_w / 2, content_top - image_h / 2, "Sem imagem")

    # Miniaturas
    thumb_y = content_top - image_h - 47
    thumb_w = (left_w - 18) / 4
    for idx in range(4):
        tx = left_x + idx * (thumb_w + 6)
        _draw_round_rect(canvas_obj, tx, thumb_y, thumb_w, 42, fill_color=card_fill, stroke_color=card_border, radius=4)
        if idx < len(image_paths):
            _draw_image_fit(canvas_obj, image_paths[idx], tx + 3, thumb_y + 3, thumb_w - 6, 36)
        else:
            canvas_obj.setFillColor(colors.HexColor("#f1f5f9"))
            canvas_obj.roundRect(tx + 3, thumb_y + 3, thumb_w - 6, 36, 3, fill=1, stroke=0)

    # Informacoes adicionais
    info_y = 38
    info_h = thumb_y - info_y - 14
    _draw_round_rect(canvas_obj, left_x, info_y, left_w, info_h, fill_color=card_fill, stroke_color=card_border, radius=5)
    canvas_obj.setFillColor(text_dark)
    canvas_obj.setFont("Helvetica-Bold", 8)
    canvas_obj.drawString(left_x + 10, info_y + info_h - 18, "Informacoes Adicionais")
    add_rows = [
        ("Peso Liquido", _not_informed(product.get("net_weight"))),
        ("Peso Bruto", _not_informed(product.get("gross_weight"))),
        ("Volume", _not_informed(product.get("volume"))),
        ("Localizacao", _not_informed(product.get("location"))),
        ("Estoque Atual", str(_int_or_zero(product.get("stock_qty")))),
        ("Data do Relatorio", datetime.now().strftime("%d/%m/%Y %H:%M")),
    ]
    row_y = info_y + info_h - 40
    for label, value in add_rows:
        canvas_obj.setFillColor(text_dark)
        canvas_obj.setFont("Helvetica", 7.2)
        canvas_obj.drawString(left_x + 10, row_y, label)
        canvas_obj.setFont("Helvetica-Bold", 7.2)
        canvas_obj.drawRightString(left_x + left_w - 10, row_y, str(value)[:28])
        row_y -= 19

    # Card de dados
    right_card_y = 38
    right_card_h = content_top - right_card_y
    _draw_round_rect(canvas_obj, right_x, right_card_y, right_w, right_card_h, fill_color=card_fill, stroke_color=card_border, radius=5)

    tab_y = content_top - 22
    tabs = ["Dados Gerais", "Estoque", "Fornecedores", "Imagens"]
    tab_x = right_x + 14
    for index, tab in enumerate(tabs):
        canvas_obj.setFillColor(primary if index == 0 else text_dark)
        canvas_obj.setFont("Helvetica-Bold" if index == 0 else "Helvetica", 8)
        canvas_obj.drawString(tab_x, tab_y, tab)
        if index == 0:
            canvas_obj.setStrokeColor(primary)
            canvas_obj.setLineWidth(1.3)
            canvas_obj.line(tab_x, tab_y - 7, tab_x + 55, tab_y - 7)
        tab_x += 86
    canvas_obj.setStrokeColor(card_border)
    canvas_obj.setLineWidth(0.7)
    canvas_obj.line(right_x + 12, tab_y - 8, right_x + right_w - 12, tab_y - 8)

    code = _text(product.get("sku") or product.get("reference") or product.get("id"))
    cost = _float_or_zero(product.get("cost_price"))
    price = _float_or_zero(product.get("price"))
    product_type = _text(product.get("type") or "Produto")
    if product_type.lower() == "product":
        product_type = "Produto"

    field_y = tab_y - 42
    row_gap = 4
    col_gap = 7
    col2 = (right_w - 28 - col_gap) / 2
    col3 = (right_w - 28 - (col_gap * 2)) / 3
    field_x = right_x + 14

    _draw_field(canvas_obj, field_x, field_y, col2, "Codigo", code, required=True)
    _draw_field(canvas_obj, field_x + col2 + col_gap, field_y, col2, "Codigo de Barras (EAN)", product.get("barcode"))
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, right_w - 28, "Descricao", product.get("name"), required=True)
    field_y -= 30 + row_gap

    short_description = product.get("short_description") or product.get("description") or product.get("name")
    _draw_field(canvas_obj, field_x, field_y, right_w - 28, "Descricao Resumida", short_description)
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col3, "Categoria", product.get("category"), required=True)
    _draw_field(canvas_obj, field_x + col3 + col_gap, field_y, col3, "Subcategoria", product.get("subcategory"))
    _draw_field(canvas_obj, field_x + (col3 + col_gap) * 2, field_y, col3, "Marca", product.get("brand") or "FTHEC")
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col3, "Modelo", product.get("model"))
    _draw_field(canvas_obj, field_x + col3 + col_gap, field_y, col3, "Genero", product.get("gender"), required=True)
    _draw_field(canvas_obj, field_x + (col3 + col_gap) * 2, field_y, col3, "Tipo", product_type)
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col3, "Cor", _first_variant_color(product), required=True)
    _draw_field(canvas_obj, field_x + col3 + col_gap, field_y, col3, "Tamanho", _first_variant_size(product), required=True)
    _draw_field(canvas_obj, field_x + (col3 + col_gap) * 2, field_y, col3, "Colecao", product.get("collection"))
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col3, "Referencia", product.get("reference") or code)
    _draw_field(canvas_obj, field_x + col3 + col_gap, field_y, col3, "NCM", product.get("ncm_code"))
    _draw_field(canvas_obj, field_x + (col3 + col_gap) * 2, field_y, col3, "CEST", product.get("cest"))
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, right_w - 28, "Material/Composicao", product.get("material") or product.get("composition"), height=34, max_lines=2)
    field_y -= 34 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col2, "Fornecedor", product.get("supplier") or product.get("supplier_name"))
    _draw_field(canvas_obj, field_x + col2 + col_gap, field_y, col2, "Unidade", product.get("unit") or "UN - Unidade")
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col2, "Preco de Custo (R$)", _format_money(cost), required=True)
    _draw_field(canvas_obj, field_x + col2 + col_gap, field_y, col2, "Preco de Venda (R$)", _format_money(price), required=True)
    field_y -= 30 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col2, "Markup (%)", _format_percent(_calc_markup(product)))
    _draw_field(canvas_obj, field_x + col2 + col_gap, field_y, col2, "Margem (%)", _format_percent(_calc_margin(product)))
    field_y -= 30 + row_gap

    description = product.get("full_description") or product.get("description") or _variant_summary(product)
    _draw_field(canvas_obj, field_x, field_y, right_w - 28, "Descricao Completa", description, height=42, max_lines=3)
    field_y -= 42 + row_gap

    _draw_field(canvas_obj, field_x, field_y, col2, "Situacao", product.get("status") or "Ativo")
    flag_x = field_x + col2 + col_gap + 4
    canvas_obj.setFillColor(text_dark)
    canvas_obj.setFont("Helvetica-Bold", 6.8)
    canvas_obj.drawString(flag_x, field_y + 22, "Configuracao")
    checkbox_y = field_y + 9
    for idx, label in enumerate(["Produto para Revenda", "Controla Estoque"]):
        cy = checkbox_y - idx * 13
        canvas_obj.setFillColor(primary)
        canvas_obj.rect(flag_x, cy, 7, 7, fill=1, stroke=0)
        canvas_obj.setFillColor(colors.white)
        canvas_obj.setFont("Helvetica-Bold", 6)
        canvas_obj.drawString(flag_x + 1.5, cy + 1, "x")
        canvas_obj.setFillColor(text_dark)
        canvas_obj.setFont("Helvetica", 7.2)
        canvas_obj.drawString(flag_x + 12, cy + 1, label)

    canvas_obj.setFillColor(muted)
    canvas_obj.setFont("Helvetica", 6.5)
    canvas_obj.drawRightString(page_w - 20, 16, f"Gerado em {datetime.now().strftime('%d/%m/%Y %H:%M')}")

    return image_count


def write_showcase_report(
    output_path: str | Path,
    products: list[dict[str, Any]],
    *,
    catalog_name: str = "Vitrine FTHEC",
) -> dict[str, Any]:
    """Gera um PDF visual de vitrine com uma ficha por produto."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    path = _with_default_suffix(Path(output_path), ".pdf")
    path.parent.mkdir(parents=True, exist_ok=True)

    pdf = canvas.Canvas(str(path), pagesize=landscape(A4))
    image_count = 0
    total_pages = len(products)
    for page_number, product in enumerate(products, start=1):
        image_count += _draw_product_showcase_page(
            pdf,
            product,
            page_number=page_number,
            total_pages=total_pages,
            catalog_name=catalog_name,
        )
        if page_number < total_pages:
            pdf.showPage()
    pdf.save()

    return {
        "path": str(path),
        "product_count": len(products),
        "image_count": image_count,
        "format": "pdf",
    }


def write_showcase_export(
    output_path: str | Path,
    products: list[dict[str, Any]],
    *,
    catalog_name: str = "Vitrine FTHEC",
) -> dict[str, Any]:
    """Salva um JSON simples ou um ZIP contendo catalog.json e imagens locais."""
    path = Path(output_path)
    if path.suffix.lower() not in {".json", ".zip"}:
        path = _with_default_suffix(path, ".zip")

    catalog = build_showcase_catalog(products, catalog_name=catalog_name)

    if path.suffix.lower() == ".json":
        path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"path": str(path), "product_count": len(products), "image_count": 0, "format": "json"}

    image_count = 0
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for index, product in enumerate(products, start=1):
            source = Path(_text(product.get("photo_path")))
            if not source.is_file():
                continue

            product_name = _text(product.get("name") or product.get("sku") or product.get("id"))
            image_name = f"{index:04d}-{safe_slug(product_name)}{source.suffix.lower() or '.jpg'}"
            archive_name = f"images/{image_name}"
            zf.write(source, archive_name)

            if index - 1 < len(catalog["products"]):
                catalog["products"][index - 1]["photo"] = archive_name
                catalog["products"][index - 1]["images"] = [archive_name]
            image_count += 1

        zf.writestr("catalog.json", json.dumps(catalog, ensure_ascii=False, indent=2))

    return {"path": str(path), "product_count": len(products), "image_count": image_count, "format": "zip"}
