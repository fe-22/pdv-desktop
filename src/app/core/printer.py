import calendar
import json
from datetime import datetime
from pathlib import Path
from textwrap import wrap
from app.core.auth import current_session
from app.core.config import settings

RECEIPT_COLUMNS_80MM = 48
RECEIPT_COLUMNS_58MM = 28


def _line(char: str = "=", columns: int = RECEIPT_COLUMNS_80MM) -> str:
    return char * columns


def _fit(text, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    return str(text or "").replace("\r", " ").replace("\n", " ")[:columns]


def _label_line(label: str, value, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    return _fit(f"{label}: {value}", columns)


def _label_block(label: str, value, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    prefix = f"{label}: "
    available = max(columns - len(prefix), 8)
    lines = _wrap_lines(value, available)
    if not lines:
        return _fit(prefix.rstrip(), columns)
    out = [f"{prefix}{lines[0]}"]
    out.extend(f"{' ' * len(prefix)}{line}" for line in lines[1:])
    return "\n".join(_fit(line, columns) for line in out)


def _money_line(label: str, value, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    prefix = f"{label}: R$ "
    amount_width = max(columns - len(prefix), 1)
    return f"{prefix}{float(value):>{amount_width}.2f}"[:columns]


def _money(value) -> str:
    return f"{float(value or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _row_money(label: str, value, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    amount = _money(value)
    return f"{_fit(label, max(columns - len(amount), 1)).ljust(columns - len(amount))}{amount}"


def _section(title: str, columns: int = RECEIPT_COLUMNS_80MM) -> str:
    return f"{_line('-', columns)}\n{_fit(title, columns).center(columns)}\n{_line('-', columns)}\n"


def _wrap_lines(text, columns: int = RECEIPT_COLUMNS_80MM) -> list[str]:
    value = str(text or "").strip()
    if not value:
        return []
    lines: list[str] = []
    for part in value.replace("\r", "\n").split("\n"):
        lines.extend(wrap(part.strip(), width=columns) or [""])
    return [_fit(line, columns) for line in lines]


def _format_datetime(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return datetime.now().strftime("%d/%m/%Y %H:%M")
    try:
        return datetime.fromisoformat(raw).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return raw[:16]


def _parse_datetime(value) -> datetime:
    raw = str(value or "").strip()
    if not raw:
        return datetime.now()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return datetime.now()


def _add_months(value: datetime, months: int) -> datetime:
    month_index = value.month - 1 + int(months)
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _installment_due_dates(sale_datetime, installments: int) -> list[str]:
    base = _parse_datetime(sale_datetime)
    return [_add_months(base, idx).strftime("%d/%m/%Y") for idx in range(1, int(installments) + 1)]


def _normalize_columns(columns, default: int = RECEIPT_COLUMNS_80MM) -> int:
    return max(int(columns or default), RECEIPT_COLUMNS_58MM)


def _payment_label(payment_method: str | None) -> str:
    mapping = {
        "cash": "Dinheiro",
        "pix": "Pix",
        "card": "Cartao",
        "carne": "Carne",
        "credit": "Vale Credito",
        "gift_card": "Vale Presente",
    }
    return mapping.get((payment_method or "").strip().lower(), payment_method or "Dinheiro")


def _company_info():
    empresa = str(getattr(current_session, "company_name", "") or "").strip() or "FTHEC ERP Enterprise"
    cnpj = str(getattr(current_session, "company_cnpj", "") or "").strip()
    address = str(getattr(current_session, "company_address", "") or "").strip()
    phone = str(getattr(current_session, "company_phone", "") or "").strip()

    # Fallback legado: settings.json quando não houver sessão definida
    if not cnpj and not address and not phone and empresa == "FTHEC ERP Enterprise":
        settings_path = Path(settings.settings_file_path)
        if settings_path.exists():
            try:
                with open(settings_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    empresa = str(data.get("company_name", empresa) or empresa).upper()
                    cnpj = str(data.get("cnpj", "") or "")
                    address = str(data.get("address", "") or "")
                    phone = str(data.get("phone", "") or "")
            except Exception:
                pass

    return empresa, cnpj, address, phone


def _company_header(columns: int = RECEIPT_COLUMNS_80MM) -> str:
    empresa, cnpj, address, phone = _company_info()
    cupom = f"{_fit(empresa, columns).center(columns)}\n"
    if cnpj:
        cupom += f"{_label_line('CNPJ', cnpj, columns)}\n"
    if address:
        for idx, line in enumerate(_wrap_lines(address, columns - 5)):
            prefix = "END: " if idx == 0 else "     "
            cupom += f"{prefix}{line}\n"
    if phone:
        cupom += f"{_label_line('CONTATO', phone, columns)}\n"
    return cupom


def gerar_recibo_texto(
    venda_id,
    itens,
    total,
    payment_method=None,
    installments=None,
    installment_value=None,
    interest_rate=None,
    customer_name=None,
    sale_datetime=None,
    customer_document=None,
    customer_phone=None,
    customer_address=None,
    discount=0.0,
    columns=RECEIPT_COLUMNS_80MM,
    cash_received=None,
    cash_change=None,
    credit_code=None,
    credit_used=None,
    extra_payment_method=None,
    extra_payment_value=None,
    credit_change_code=None,
    credit_change_value=None,
    sale_channel=None,
    freight_value=None,
    delivery_address=None,
    delivery_reference=None,
    delivery_carrier=None,
    delivery_tracking_code=None,
):
    """Gera cupom compacto de venda."""
    columns = _normalize_columns(columns)
    created_at = _format_datetime(sale_datetime)
    total_bruto = sum(float(it.get("price", 0.0) or 0.0) * float(it.get("qty", 0) or 0) for it in itens)
    total_liquido = float(total or 0.0)

    cupom = _company_header(columns)
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{f'COMPROVANTE DE VENDA #{venda_id}'.center(columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{'NAO E DOCUMENTO FISCAL'.center(columns)}\n"
    cupom += f"{_label_block('Data', created_at, columns)}\n"
    cupom += f"{_label_block('Codigo troca', f'VENDA-{venda_id}', columns)}\n"
    cupom += f"{_label_block('Cliente', customer_name or 'Consumidor Final', columns)}\n"
    if customer_document:
        cupom += f"{_label_block('Documento', customer_document, columns)}\n"
    if customer_phone:
        cupom += f"{_label_block('Telefone', customer_phone, columns)}\n"
    channel = str(sale_channel or "").strip().lower()
    if channel:
        channel_label = {
            "counter": "Balcao",
            "delivery": "Delivery",
            "pickup": "Retirada",
        }.get(channel, str(sale_channel))
        cupom += f"{_label_block('Tipo venda', channel_label, columns)}\n"
    if channel == "delivery":
        cupom += _section("DADOS DELIVERY", columns)
        if delivery_tracking_code:
            cupom += f"{_label_block('Entrega', delivery_tracking_code, columns)}\n"
        if delivery_carrier:
            cupom += f"{_label_block('Transportador', delivery_carrier, columns)}\n"
        if delivery_address:
            cupom += f"{_label_block('Endereco', delivery_address, columns)}\n"
        if delivery_reference:
            cupom += f"{_label_block('Referencia', delivery_reference, columns)}\n"

    cupom += f"{_line('-', columns)}\n"
    cupom += f"{'ITENS VENDIDOS'.center(columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    if columns >= 45:
        cupom += f"{'ITEM'.ljust(20)} {'QTD'.rjust(3)} {'PRECO'.rjust(9)} {'TOTAL'.rjust(10)}\n"
        for it in itens:
            sku = str(it.get("sku") or it.get("product_id") or "").strip()
            prefix = f"{sku} " if sku else ""
            nome = _fit(f"{prefix}{it.get('name') or ''}", 20)
            qty = int(float(it.get("qty", 0) or 0))
            price = float(it.get("price", 0.0) or 0.0)
            item_total = price * qty
            cupom += f"{nome.ljust(20)} {str(qty).rjust(3)} {_money(price).rjust(9)} {_money(item_total).rjust(10)}\n"
    else:
        cupom += "ITEM\n"
        cupom += f"{'QTD'.rjust(5)} {'PRECO'.rjust(10)} {'TOTAL'.rjust(10)}\n"
        for it in itens:
            sku = str(it.get("sku") or it.get("product_id") or "").strip()
            prefix = f"{sku} " if sku else ""
            nome = f"{prefix}{it.get('name') or ''}"
            qty = int(float(it.get("qty", 0) or 0))
            price = float(it.get("price", 0.0) or 0.0)
            item_total = price * qty
            for line in _wrap_lines(nome, columns):
                cupom += f"{line}\n"
            cupom += f"{str(qty).rjust(5)} {_money(price).rjust(10)} {_money(item_total).rjust(10)}\n"

    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_row_money('Total Bruto', total_bruto, columns)}\n"
    if float(discount or 0.0):
        cupom += f"{_row_money('Descontos', discount, columns)}\n"
    if freight_value is not None and float(freight_value or 0.0) > 0.0:
        cupom += f"{_row_money('Frete', freight_value, columns)}\n"
    cupom += f"{_row_money('Total da compra', total_liquido, columns)}\n"
    cupom += f"{_label_block('Forma pagamento', _payment_label(payment_method), columns)}\n"
    if (payment_method or "").strip().lower() == "cash" and cash_received is not None:
        cupom += f"{_row_money('Valor recebido', cash_received, columns)}\n"
        cupom += f"{_row_money('Troco', cash_change or 0.0, columns)}\n"
    has_credit_details = any(
        value is not None
        for value in (
            credit_code,
            credit_used,
            extra_payment_method,
            extra_payment_value,
            credit_change_code,
            credit_change_value,
        )
    )
    if has_credit_details:
        cupom += _section("DETALHE PAGAMENTO", columns)
        if credit_code:
            cupom += f"{_label_block('Vale usado', credit_code, columns)}\n"
        if credit_used is not None:
            cupom += f"{_row_money('Valor no vale', credit_used, columns)}\n"
        if extra_payment_value is not None and float(extra_payment_value or 0.0) > 0.0:
            cupom += f"{_label_block('Pagto diferenca', _payment_label(extra_payment_method), columns)}\n"
            cupom += f"{_row_money('Valor diferenca', extra_payment_value, columns)}\n"
        if credit_change_code:
            cupom += f"{_label_block('Novo vale', credit_change_code, columns)}\n"
        if credit_change_value is not None and float(credit_change_value or 0.0) > 0.0:
            cupom += f"{_row_money('Saldo restante', credit_change_value, columns)}\n"
    if (payment_method or "").strip().lower() == "carne":
        if installments:
            cupom += f"{_label_block('Parcelas', f'{int(installments)}x', columns)}\n"
        if installment_value is not None:
            cupom += f"{_row_money('Valor Parcela', installment_value, columns)}\n"
        if interest_rate is not None:
            cupom += f"{_label_block('Juros', f'{float(interest_rate):.2f}%', columns)}\n"
        if installments:
            parcel_value = float(installment_value) if installment_value is not None else total_liquido / int(installments)
            cupom += _section("VENCIMENTOS", columns)
            for idx, due_date in enumerate(_installment_due_dates(sale_datetime, int(installments)), start=1):
                label = f"{idx:02d}/{int(installments):02d} {due_date}"
                amount = _money(parcel_value)
                cupom += f"{_fit(label, max(columns - len(amount), 1)).ljust(columns - len(amount))}{amount}\n"

    cupom += f"{_line('-', columns)}\n"
    cupom += f"{'Obrigado pela preferencia!'.center(columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_fechamento_caixa_texto(
    session_id,
    opened_at,
    closed_at,
    opened_by,
    opening_cash,
    cash_sales_total,
    expected_cash,
    closing_cash,
    diff_value,
    pix_sales_total=0.0,
    card_sales_total=0.0,
    carne_sales_total=0.0,
    credit_sales_total=0.0,
    sales_total=None,
    cash_entries_total=0.0,
    cash_withdrawals_total=0.0,
    manager_id=None,
    manager_name=None,
    returns_summary=None,
    exchanges_summary=None,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera comprovante de diferenca no fechamento de caixa."""
    columns = _normalize_columns(columns)
    diff = float(diff_value or 0.0)
    status = "SOBRA" if diff > 0 else "FALTA" if diff < 0 else "SEM DIFERENCA"

    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{'FECHAMENTO DE CAIXA'.center(columns)}\n"
    cupom += f"{status.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Caixa', f'#{session_id}', columns)}\n"
    cupom += f"{_label_block('Abertura', _format_datetime(opened_at), columns)}\n"
    cupom += f"{_label_block('Fechamento', _format_datetime(closed_at), columns)}\n"
    cupom += f"{_label_block('Operador', opened_by or 'Nao informado', columns)}\n"
    if manager_id or manager_name:
        manager = f"{manager_name or ''} #{manager_id or ''}".strip()
        cupom += f"{_label_block('Gerente', manager, columns)}\n"

    cupom += _section("RESUMO", columns)
    cupom += f"{_row_money('Saldo inicial', opening_cash, columns)}\n"
    cupom += f"{_row_money('Vendas dinheiro', cash_sales_total, columns)}\n"
    if float(cash_entries_total or 0.0):
        cupom += f"{_row_money('Entradas caixa', cash_entries_total, columns)}\n"
    if float(cash_withdrawals_total or 0.0):
        cupom += f"{_row_money('Sangrias', cash_withdrawals_total, columns)}\n"
    if float(pix_sales_total or 0.0):
        cupom += f"{_row_money('Vendas Pix', pix_sales_total, columns)}\n"
    if float(card_sales_total or 0.0):
        cupom += f"{_row_money('Vendas Cartao', card_sales_total, columns)}\n"
    if float(carne_sales_total or 0.0):
        cupom += f"{_row_money('Vendas Carne', carne_sales_total, columns)}\n"
    if float(credit_sales_total or 0.0):
        cupom += f"{_row_money('Vendas Vale Cred', credit_sales_total, columns)}\n"
    if sales_total is not None:
        cupom += f"{_row_money('Total vendido', sales_total, columns)}\n"
    cupom += f"{_row_money('Esperado em caixa', expected_cash, columns)}\n"
    cupom += f"{_row_money('Valor contado', closing_cash, columns)}\n"
    cupom += f"{_row_money('Diferenca', diff, columns)}\n"

    returns = returns_summary or {}
    exchanges = exchanges_summary or {}
    if int(returns.get("count", 0) or 0) or int(exchanges.get("count", 0) or 0):
        cupom += _section("DEVOLUCOES / TROCAS", columns)
        if int(returns.get("count", 0) or 0):
            returns_label = f"{int(returns.get('count', 0))} registro(s) / {int(returns.get('qty', 0))} item(ns)"
            cupom += f"{_label_block('Devolucoes', returns_label, columns)}\n"
            cupom += f"{_row_money('Valor devolvido', returns.get('total', 0.0), columns)}\n"
            for line in list(returns.get("lines", []))[:8]:
                label = f"Venda #{line.get('sale_id')} {line.get('qty')}x {line.get('product')}"
                cupom += f"{_fit(label, columns)}\n"
            extra_returns = max(0, len(returns.get("lines", [])) - 8)
            if extra_returns:
                cupom += f"{_fit(f'+ {extra_returns} devolucao(oes)', columns)}\n"
        if int(exchanges.get("count", 0) or 0):
            exchanges_label = f"{int(exchanges.get('count', 0))} registro(s) / {int(exchanges.get('qty', 0))} item(ns)"
            cupom += f"{_label_block('Trocas', exchanges_label, columns)}\n"
            cupom += f"{_row_money('Dif. trocas', exchanges.get('difference', 0.0), columns)}\n"
            for line in list(exchanges.get("lines", []))[:8]:
                old_product = line.get("old_product") or "Produto anterior"
                new_product = line.get("new_product") or "Produto novo"
                label = f"Venda #{line.get('sale_id')} {line.get('qty')}x"
                cupom += f"{_fit(label, columns)}\n"
                cupom += f"{_fit(f'{old_product} -> {new_product}', columns)}\n"
            extra_exchanges = max(0, len(exchanges.get("lines", [])) - 8)
            if extra_exchanges:
                cupom += f"{_fit(f'+ {extra_exchanges} troca(s)', columns)}\n"

    cupom += _section("JUSTIFICATIVA", columns)
    cupom += f"{_fit('Motivo: ' + ('_' * columns), columns)}\n"
    cupom += f"{_line('_', columns)}\n"
    cupom += f"{_line('_', columns)}\n"

    cupom += _section("ASSINATURAS", columns)
    cupom += "\n"
    cupom += f"{_fit('Caixa: ' + ('_' * columns), columns)}\n"
    cupom += f"{_fit(opened_by or '', columns).center(columns)}\n"
    cupom += "\n"
    cupom += f"{_fit('Gerente: ' + ('_' * columns), columns)}\n"
    cupom += f"{_fit(manager_name or '', columns).center(columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_sangria_caixa_texto(
    *,
    session_id,
    operator_name,
    value,
    reason,
    created_at=None,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera comprovante de sangria/retirada do caixa."""
    columns = _normalize_columns(columns)
    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{'COMPROVANTE DE SANGRIA'.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Caixa', f'#{session_id}', columns)}\n"
    cupom += f"{_label_block('Operador', operator_name or 'Nao informado', columns)}\n"
    cupom += f"{_label_block('Data', _format_datetime(created_at), columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_row_money('Valor retirado', value, columns)}\n"
    if reason:
        cupom += f"{_label_block('Motivo', reason, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += "\n"
    cupom += f"{_fit('Operador: ' + ('_' * columns), columns)}\n"
    cupom += f"{_fit(operator_name or '', columns).center(columns)}\n"
    cupom += "\n"
    cupom += f"{_fit('Responsavel: ' + ('_' * columns), columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_resumo_vendas_dia_texto(
    *,
    operator_name,
    date_label,
    generated_at=None,
    sales_count=0,
    totals=None,
    sales=None,
    products=None,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera resumo das vendas do dia por operador."""
    columns = _normalize_columns(columns)
    totals = totals or {}
    sales = sales or []
    products = products or []
    generated = _format_datetime(generated_at)

    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{'RESUMO VENDAS DO DIA'.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Operador', operator_name or 'Nao informado', columns)}\n"
    cupom += f"{_label_block('Data', date_label, columns)}\n"
    cupom += f"{_label_block('Gerado em', generated, columns)}\n"
    cupom += _section("TOTAIS", columns)
    cupom += f"{_fit(f'Vendas/operacoes: {int(sales_count or 0)}', columns)}\n"
    cupom += f"{_row_money('Dinheiro', totals.get('cash', 0.0), columns)}\n"
    if float(totals.get("cash_entries", 0.0) or 0.0):
        cupom += f"{_row_money('Entradas caixa', totals.get('cash_entries', 0.0), columns)}\n"
    if float(totals.get("cash_withdrawals", 0.0) or 0.0):
        cupom += f"{_row_money('Sangrias', totals.get('cash_withdrawals', 0.0), columns)}\n"
    cupom += f"{_row_money('Pix', totals.get('pix', 0.0), columns)}\n"
    cupom += f"{_row_money('Cartao', totals.get('card', 0.0), columns)}\n"
    cupom += f"{_row_money('Carne', totals.get('carne', 0.0), columns)}\n"
    cupom += f"{_row_money('Vale Credito', totals.get('credit', 0.0), columns)}\n"
    if float(totals.get("gift_card", 0.0) or 0.0):
        cupom += f"{_row_money('Vale Presente', totals.get('gift_card', 0.0), columns)}\n"
    cupom += f"{_row_money('Total geral', totals.get('all', 0.0), columns)}\n"

    cupom += _section("PRODUTOS / ITENS", columns)
    if products:
        for item in products[:25]:
            name = item.get("name") or "Produto"
            qty = int(item.get("qty", 0) or 0)
            total = float(item.get("total", 0.0) or 0.0)
            cupom += f"{_fit(f'{qty}x {name}', columns)}\n"
            cupom += f"{_row_money('Total item', total, columns)}\n"
        if len(products) > 25:
            cupom += f"{_fit(f'+ {len(products) - 25} item(ns)', columns)}\n"
    else:
        cupom += f"{_fit('Nenhum item vinculado encontrado.', columns)}\n"

    cupom += _section("VENDAS", columns)
    if sales:
        for sale in sales[:30]:
            sale_id = sale.get("sale_id")
            label_id = f"#{sale_id}" if sale_id else "Operacao"
            payment = _payment_label(sale.get("payment_method"))
            created = _format_datetime(sale.get("created_at"))
            total = float(sale.get("total", 0.0) or 0.0)
            cupom += f"{_fit(f'{label_id} {created}', columns)}\n"
            cupom += f"{_label_block('Forma', payment, columns)}\n"
            cupom += f"{_row_money('Valor', total, columns)}\n"
        if len(sales) > 30:
            cupom += f"{_fit(f'+ {len(sales) - 30} venda(s)', columns)}\n"
    else:
        cupom += f"{_fit('Nenhuma venda encontrada.', columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_credito_cliente_texto(
    code,
    value,
    customer_name=None,
    kind="credit",
    origin_sale_id=None,
    created_at=None,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera cupom de crédito de devolução ou vale presente."""
    columns = _normalize_columns(columns)
    title = "VALE PRESENTE" if (kind or "").lower() == "gift" else "VALE CREDITO"
    created = _format_datetime(created_at)

    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{title.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Codigo', code, columns)}\n"
    cupom += f"{_label_block('Emissao', created, columns)}\n"
    if customer_name:
        cupom += f"{_label_block('Cliente', customer_name, columns)}\n"
    if origin_sale_id:
        cupom += f"{_label_block('Origem', f'Venda #{origin_sale_id}', columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_row_money('Valor disponivel', value, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    for line in _wrap_lines("Apresente este codigo no PDV para utilizar.", columns):
        cupom += f"{line}\n"
    for line in _wrap_lines("Saldo sujeito a consulta no sistema.", columns):
        cupom += f"{line}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_comprovante_devolucao_carne_texto(
    sale_id,
    return_value,
    settled_value=0.0,
    customer_name=None,
    reason=None,
    created_at=None,
    settled_installments=None,
    remaining_value=0.0,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera comprovante de devolução com baixa de parcelas do carnê."""
    columns = _normalize_columns(columns)
    created = _format_datetime(created_at)
    settled_installments = settled_installments or []

    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{'COMPROVANTE DEVOLUCAO CARNE'.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Venda', f'#{sale_id}', columns)}\n"
    cupom += f"{_label_block('Emissao', created, columns)}\n"
    if customer_name:
        cupom += f"{_label_block('Cliente', customer_name, columns)}\n"
    if reason:
        cupom += f"{_label_block('Motivo', reason, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_row_money('Valor devolvido', return_value, columns)}\n"
    cupom += f"{_row_money('Baixado no carne', settled_value, columns)}\n"
    cupom += f"{_row_money('Saldo carne venda', remaining_value, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    if settled_installments:
        cupom += f"{_fit('Parcelas baixadas:', columns)}\n"
        for row in settled_installments:
            installment = f"{int(row.get('installment_no', 0) or 0)}/{int(row.get('installment_count', 0) or 0)}"
            status = row.get("status") or ""
            value = float(row.get("paid_value", 0.0) or 0.0)
            cupom += f"{_fit(f'Parc. {installment} - {status}', columns)}\n"
            cupom += f"{_row_money('Valor baixa', value, columns)}\n"
    else:
        for line in _wrap_lines("Nenhuma parcela em aberto foi encontrada para baixa.", columns):
            cupom += f"{line}\n"
    cupom += f"{_line('-', columns)}\n"
    for line in _wrap_lines("Este comprovante registra a devolucao e a baixa financeira vinculada ao carne.", columns):
        cupom += f"{line}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom


def gerar_comprovante_pagamento_carne_texto(
    receivable_id,
    sale_id,
    customer_name,
    installment_no,
    installment_count,
    paid_value,
    remaining_installment_value=0.0,
    remaining_customer_installments=0,
    remaining_customer_value=0.0,
    paid_at=None,
    paid_by=None,
    columns=RECEIPT_COLUMNS_80MM,
):
    """Gera comprovante de pagamento de parcela do carnê."""
    columns = _normalize_columns(columns)
    paid_at_label = _format_datetime(paid_at)

    cupom = _company_header(columns)
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{'COMPROVANTE PAGAMENTO CARNE'.center(columns)}\n"
    cupom += f"{_line('=', columns)}\n"
    cupom += f"{_label_block('Recebivel', f'#{receivable_id}', columns)}\n"
    if sale_id:
        cupom += f"{_label_block('Venda', f'#{sale_id}', columns)}\n"
    cupom += f"{_label_block('Emissao', paid_at_label, columns)}\n"
    if customer_name:
        cupom += f"{_label_block('Cliente', customer_name, columns)}\n"
    if paid_by:
        cupom += f"{_label_block('Recebido por', paid_by, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_fit(f'Parcela paga: {int(installment_no or 1)}/{int(installment_count or 1)}', columns)}\n"
    cupom += f"{_row_money('Valor pago', paid_value, columns)}\n"
    cupom += f"{_row_money('Saldo desta parcela', remaining_installment_value, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    cupom += f"{_fit('Situacao do cliente no carne:', columns)}\n"
    cupom += f"{_fit(f'Parcelas em aberto: {int(remaining_customer_installments or 0)}', columns)}\n"
    cupom += f"{_row_money('Total em aberto', remaining_customer_value, columns)}\n"
    cupom += f"{_line('-', columns)}\n"
    for line in _wrap_lines("Guarde este comprovante como registro do pagamento realizado.", columns):
        cupom += f"{line}\n"
    cupom += f"{_line('-', columns)}\n"
    return cupom
