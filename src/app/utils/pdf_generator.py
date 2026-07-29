import os
import re
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader

class PDFGenerator:
    
    @staticmethod
    def _draw_header(c, title, empresa_nome="FTHEC ERP Enterprise"):
        """Função auxiliar para desenhar cabeçalho padrão em todos os documentos"""
        width, height = A4
        # Fundo do cabeçalho
        c.setFillColor(colors.darkblue)
        c.rect(0, height - 80, width, 80, fill=True, stroke=False)
        
        # Textos
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(30, height - 35, empresa_nome)
        
        c.setFont("Helvetica", 10)
        c.drawString(30, height - 55, f"{title}")
        c.drawString(30, height - 70, f"Emissão: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        
        # Reseta cor para preto para o corpo do texto
        c.setFillColor(colors.black)
        return height - 100 # Retorna posição Y onde o conteúdo deve começar

    @staticmethod
    def gerar_dre_pdf(dados_dre, filename="Relatorio_DRE.pdf"):
        """Gera o PDF do Financeiro"""
        c = canvas.Canvas(filename, pagesize=A4)
        y = PDFGenerator._draw_header(c, "RELATÓRIO FINANCEIRO (DRE)")
        
        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, y, "Demonstrativo do Resultado do Exercício")
        y -= 40
        
        c.setFont("Helvetica", 12)
        total_rec = 0
        total_desp = 0
        
        for linha in dados_dre:
            tipo = linha.get('tipo', 'neutro')
            valor = linha.get('valor', 0.0)
            
            # Cores dinâmicas
            if tipo == 'receita': 
                c.setFillColor(colors.green)
                total_rec += valor
            elif tipo == 'despesa': 
                c.setFillColor(colors.red)
                total_desp += valor
            else: 
                c.setFillColor(colors.black)
                
            c.drawString(50, y, f"{linha['descricao']}")
            # Alinha valor à direita (simulado)
            c.drawRightString(500, y, f"R$ {valor:,.2f}")
            
            # Linha pontilhada visual
            c.setStrokeColor(colors.lightgrey)
            c.line(50, y-5, 500, y-5)
            
            y -= 25
            
            if y < 50: 
                c.showPage()
                y = 800 
            
        # Totalizador
        y -= 15
        lucro = total_rec - total_desp
        
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, y, "RESULTADO LÍQUIDO:")
        
        cor_final = colors.green if lucro >= 0 else colors.red
        c.setFillColor(cor_final)
        c.drawRightString(500, y, f"R$ {lucro:,.2f}")
        
        c.save()
        return os.path.abspath(filename)

    @staticmethod
    def gerar_inventario_pdf(produtos, filename="Relatorio_Estoque.pdf"):
        """Gera o PDF do Estoque"""
        c = canvas.Canvas(filename, pagesize=A4)
        y = PDFGenerator._draw_header(c, "POSIÇÃO DE ESTOQUE")
        
        # Cabeçalho da Tabela
        c.setFillColor(colors.lightgrey)
        c.rect(40, y-5, 520, 20, fill=True, stroke=False)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, "PRODUTO")
        c.drawString(350, y, "QTD")
        c.drawString(450, y, "VALOR UNIT.")
        
        y -= 30
        c.setFont("Helvetica", 10)
        
        for p in produtos:
            # Espera tupla: (id, nome, custo, preco, estoque, min)
            nome = str(p[1])
            qtd = str(p[4])
            try: preco = f"R$ {float(p[3]):.2f}"
            except: preco = "R$ 0.00"
            
            c.drawString(50, y, nome[:55]) # Corta nomes muito longos
            c.drawString(350, y, qtd)
            c.drawString(450, y, preco)
            
            y -= 20
            if y < 50:
                c.showPage()
                y = 800
                
        c.save()
        return os.path.abspath(filename)

    @staticmethod
    def gerar_certificado_qualidade(empresa, lote_info, resultados):
        """Gera o Laudo Técnico do Laboratório"""
        # Garante pasta
        folder = "laudos_qualidade"
        if not os.path.exists(folder): os.makedirs(folder)
        filename = f"{folder}/Laudo_{lote_info['lote_num']}.pdf"
        
        c = canvas.Canvas(filename, pagesize=A4)
        y = PDFGenerator._draw_header(c, "CERTIFICADO DE ANÁLISE (COA)", empresa['razao_social'])
        
        # Dados do Lote
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, y, f"PRODUTO: {lote_info['produto']}")
        y -= 20
        c.drawString(50, y, f"LOTE: {lote_info['lote_num']}")
        y -= 40
        
        # Tabela de Resultados
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, "PARÂMETRO")
        c.drawString(250, y, "ESPECIFICAÇÃO")
        c.drawString(400, y, "RESULTADO")
        c.line(50, y-5, 550, y-5)
        y -= 25
        
        c.setFont("Helvetica", 10)
        for res in resultados:
            c.setFillColor(colors.black)
            c.drawString(50, y, str(res['param']))
            c.drawString(250, y, str(res['spec']))
            
            # Status Colorido
            status = res['status']
            if "APROVADO" in status: c.setFillColor(colors.green)
            elif "REPROVADO" in status: c.setFillColor(colors.red)
            else: c.setFillColor(colors.orange)
            
            c.drawString(400, y, f"{res['medido']} ({status})")
            y -= 20
            
        # Assinatura
        y -= 60
        c.setStrokeColor(colors.black)
        c.line(50, y, 250, y)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, y-10, "Responsável Técnico - CRQ IV Região")
        c.drawString(50, y-20, "Documento assinado digitalmente pelo sistema FTHEC ERP Enterprise")
        
        c.save()
        return os.path.abspath(filename)

    @staticmethod
    def gerar_orcamento_b2b(dados_empresa=None, dados_cliente=None, itens=None):
        """
        Gera Orçamento/OS (Substitui o antigo FPDF).
        Isso garante que o botão 'Emitir Nota/Recibo' do PDV funcione.
        """
        # Garante pasta
        folder = "documentos"
        if not os.path.exists(folder): os.makedirs(folder)
        filename = f"{folder}/Doc_{datetime.now().strftime('%H%M%S')}.pdf"
        
        c = canvas.Canvas(filename, pagesize=A4)
        
        # Dados padrão
        emp = dados_empresa or {"razao_social": "FTHEC ERP Enterprise", "cnpj": "00.000.000/0001-00"}
        cli = dados_cliente or {"nome": "Consumidor Final"}
        lista_itens = itens or []

        y = PDFGenerator._draw_header(c, "COMPROVANTE DE VENDA / ORÇAMENTO", emp['razao_social'])
        
        # Dados Cliente
        c.setFont("Helvetica", 12)
        c.drawString(50, y, f"Cliente: {cli['nome']}")
        y -= 30
        
        # Tabela Itens
        c.setFillColor(colors.lightgrey)
        c.rect(40, y-5, 520, 20, fill=True, stroke=False)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, "ITEM")
        c.drawString(300, y, "QTD")
        c.drawString(380, y, "UNIT")
        c.drawString(480, y, "TOTAL")
        y -= 25
        
        c.setFont("Helvetica", 10)
        total_geral = 0

        def _to_float(value, default=0.0):
            try:
                if isinstance(value, (int, float)):
                    return float(value)
                text = str(value or "").strip().replace("R$", "").replace(" ", "")
                if not text:
                    return default
                if "," in text:
                    text = text.replace(".", "").replace(",", ".")
                return float(text)
            except Exception:
                return default

        def _format_decimal(value, decimals=2):
            text = f"{float(value):,.{decimals}f}"
            return text.replace(",", "X").replace(".", ",").replace("X", ".")

        def _format_quantity(value):
            text = _format_decimal(value, 3)
            return text.rstrip("0").rstrip(",")

        def _format_money(value):
            return f"R$ {_format_decimal(value, 2)}"
        
        for item in lista_itens:
            nome = item.get('name', item.get('nome', 'Item'))
            qtd = _to_float(item.get('qty', item.get('qtd', 1)), 1)
            preco = _to_float(item.get('price', item.get('preco', 0)), 0)
            unidade = str(item.get('unit', item.get('unidade', '')) or '').strip()
            descricao = (item.get('descricao') or "").strip()
            foto = (item.get('foto') or item.get('photo_path') or "").strip()
            sub = qtd * preco
            total_geral += sub
            qtd_label = _format_quantity(qtd)
            if unidade:
                qtd_label = f"{qtd_label} {unidade}"
            preco_label = _format_money(preco)
            if unidade:
                preco_label = f"{preco_label}/{unidade}"
            
            c.drawString(50, y, str(nome)[:40])
            c.drawString(300, y, qtd_label[:12])
            c.drawString(380, y, preco_label[:16])
            c.drawString(480, y, _format_money(sub))
            y -= 20

            if descricao:
                c.setFont("Helvetica-Oblique", 9)
                c.setFillColor(colors.darkgray)
                c.drawString(60, y, f"Serviço/Descrição: {descricao[:85]}")
                c.setFillColor(colors.black)
                c.setFont("Helvetica", 10)
                y -= 15

            if foto and os.path.exists(foto):
                try:
                    img = ImageReader(foto)
                    c.drawImage(img, 60, y - 70, width=70, height=70, preserveAspectRatio=True, mask='auto')
                    y -= 80
                except Exception:
                    pass
            
            if y < 100: c.showPage(); y = 800
            
        # Total Final
        y -= 10
        c.line(40, y, 560, y)
        y -= 20
        c.setFont("Helvetica-Bold", 14)
        c.drawRightString(520, y, f"TOTAL: {_format_money(total_geral)}")
        
        c.save()
        return os.path.abspath(filename)

# --- PONTE DE COMPATIBILIDADE (CORREÇÃO DO ERRO) ---
# Esta função solta permite que os arquivos antigos chamem 'gerar_pdf_os' 
# sem saber que agora ela usa o motor novo.
def gerar_pdf_os(dados_empresa=None, dados_cliente=None, itens=None):
    def _parse_brl_to_float(value):
        try:
            s = str(value or "").strip()
            s = s.replace("R$", "").replace(" ", "").replace(".", "").replace(",", ".")
            return float(s) if s else 0.0
        except Exception:
            return 0.0

    def _extract_valor_from_descricao(descricao: str, labels: list[str]) -> float | None:
        if not descricao:
            return None
        texto = str(descricao)
        for label in labels:
            # Aceita formatos como:
            # "Serviço: 120,00" | "Servico R$ 120,00" | "Peças-80,50"
            pattern = rf"{label}\s*[:\-]?\s*(?:R\$\s*)?(\d{{1,3}}(?:\.\d{{3}})*,\d{{2}}|\d+(?:,\d{{2}})?)"
            m = re.search(pattern, texto, flags=re.IGNORECASE)
            if m:
                return _parse_brl_to_float(m.group(1))
        return None

    # Compatibilidade com chamadas antigas que enviam um dicionário único da OS
    # Ex.: gerar_pdf_os({"numero": "...", "cliente": "...", "equipamento": "...", ...})
    if isinstance(dados_empresa, dict) and dados_cliente is None and itens is None:
        dados_os = dados_empresa
        preco_item = _parse_brl_to_float(dados_os.get("total", 0))
        descricao = (dados_os.get("descricao") or "").strip()
        vehicle_info = (dados_os.get("vehicle_info") or "").strip()
        phone_info = (dados_os.get("phone_info") or "").strip()
        detalhe_extra = descricao
        if vehicle_info:
            detalhe_extra = f"{detalhe_extra}\nVeículo: {vehicle_info}" if detalhe_extra else f"Veículo: {vehicle_info}"
        if phone_info:
            detalhe_extra = f"{detalhe_extra}\nCelular: {phone_info}" if detalhe_extra else f"Celular: {phone_info}"
        valor_servico = _extract_valor_from_descricao(descricao, ["serviço", "servico", "mão de obra", "mao de obra"])
        valor_pecas = _extract_valor_from_descricao(descricao, ["peças", "pecas", "peça", "peca"])
        itens_os = []
        if valor_servico is not None:
            itens_os.append({
                "nome": "Serviço",
                "qtd": 1,
                "preco": valor_servico,
                "descricao": detalhe_extra,
                "foto": dados_os.get("photo_path", ""),
            })
        if valor_pecas is not None:
            itens_os.append({
                "nome": "Peças",
                "qtd": 1,
                "preco": valor_pecas,
                "descricao": "",
                "foto": "",
            })
        if not itens_os:
            itens_os = [{
                "nome": dados_os.get("equipamento", "Item/Serviço"),
                "qtd": 1,
                "preco": preco_item,
                "descricao": detalhe_extra,
                "foto": dados_os.get("photo_path", ""),
            }]

        empresa = {"razao_social": "FTHEC ERP Enterprise", "cnpj": "00.000.000/0001-00"}
        cliente = {"nome": dados_os.get("cliente", "Consumidor Final")}
        return PDFGenerator.gerar_orcamento_b2b(empresa, cliente, itens_os)

    return PDFGenerator.gerar_orcamento_b2b(dados_empresa, dados_cliente, itens)
