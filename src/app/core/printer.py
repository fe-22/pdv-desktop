import json
from pathlib import Path
from app.core.auth import current_session
from app.core.config import settings

def gerar_recibo_texto(venda_id, itens, total, payment_method=None, installments=None, installment_value=None, interest_rate=None, customer_name=None, sale_datetime=None):
    """Gera uma string formatada para impressão térmica de 80mm"""
    
    # Dados da empresa da sessão logada (multiempresa por licença)
    empresa = str(getattr(current_session, "company_name", "") or "").strip() or "FTHEC ERP"
    cnpj = str(getattr(current_session, "company_cnpj", "") or "").strip()
    address = str(getattr(current_session, "company_address", "") or "").strip()
    phone = str(getattr(current_session, "company_phone", "") or "").strip()

    # Fallback legado: settings.json quando não houver sessão definida
    if not cnpj and not address and not phone and empresa == "FTHEC ERP":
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

    # Montagem do Cupom
    cupom =  f"{'='*40}\n"
    cupom += f"{empresa.center(40)}\n"
    if cnpj: cupom += f"CNPJ: {cnpj.center(40)}\n"
    if address: cupom += f"END: {str(address)[:40]}\n"
    if phone: cupom += f"CONTATO: {str(phone)[:40]}\n"
    cupom += f"{'='*40}\n"
    cupom += f"CUPOM DE VENDA: #{venda_id}\n"
    if sale_datetime:
        cupom += f"DATA: {str(sale_datetime)[:19]}\n"
    if customer_name:
        cupom += f"CLIENTE: {str(customer_name)[:30]}\n"
    cupom += f"{'-'*40}\n"
    cupom += f"{'PRODUTO'.ljust(20)} {'QTD'.center(5)} {'TOTAL'.rjust(13)}\n"
    
    for it in itens:
        nome = it['name'][:18] # corta nome se for muito longo
        linha = f"{nome.ljust(20)} {str(it['qty']).center(5)} {it['price']*it['qty']:>13.2f}\n"
        cupom += linha
        
    cupom += f"{'-'*40}\n"
    cupom += f"TOTAL: R$ {total:>30.2f}\n"
    if (payment_method or "").strip().lower() == "carne":
        if installments:
            cupom += f"PARCELAS: {int(installments)}x\n"
        if installment_value is not None:
            cupom += f"VALOR PARCELA: R$ {float(installment_value):>17.2f}\n"
        if interest_rate is not None:
            cupom += f"JUROS: {float(interest_rate):.2f}%\n"
    cupom += f"{'='*40}\n"
    cupom += f"{'Obrigado pela preferência!'.center(40)}\n"
    cupom += f"{'='*40}\n"
    
    return cupom
