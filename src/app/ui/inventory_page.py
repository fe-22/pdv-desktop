from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QLineEdit, QCheckBox, QProgressBar, QMessageBox, QFileDialog
)
from PySide6.QtCore import Qt

from reportlab.graphics.barcode import createBarcodeDrawing, qr
from reportlab.graphics.barcode import code128
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from app.clients.api_client import ApiClient
from app.utils.pdf_generator import PDFGenerator

LABEL_WIDTH_MM = 95
LABEL_HEIGHT_MM = 60
LABEL_PADDING_MM = 4
LABEL_QR_SIZE_MM = 11
LABEL_BARCODE_HEIGHT_MM = 30

BARCODE_TARGET_BAR_WIDTH_MM = 0.50
BARCODE_MIN_BAR_WIDTH_MM = 0.33


class InventoryPage(QWidget):
    def __init__(self, api_base_url: str, bus=None):
        super().__init__()
        self.bus = bus
        self.client = ApiClient(api_base_url)
        self._products = []
        self.init_ui()
        self._connect_events()
        self.refresh_data()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(20)

        # --- CABEÇALHO COM KPIs ---
        kpi_layout = QHBoxLayout()
        self.card_total = self.create_kpi_card("Itens em Estoque", "1.240", "#3498db")
        self.card_critical = self.create_kpi_card("Itens Críticos", "12", "#e74c3c")
        self.card_value = self.create_kpi_card("Valor em Estoque", "R$ 45.200,00", "#2ecc71")
        
        kpi_layout.addWidget(self.card_total)
        kpi_layout.addWidget(self.card_critical)
        kpi_layout.addWidget(self.card_value)
        layout.addLayout(kpi_layout)

        # --- BARRA DE FERRAMENTAS ---
        tools = QHBoxLayout()
        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("🔍 Buscar produto no almoxarifado...")
        self.search_bar.setMinimumHeight(40)
        self.search_bar.setStyleSheet("""
            QLineEdit {
                background-color: #ffffff;
                color: #111827;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 0 10px;
            }
        """)
        
        self.check_low_stock = QCheckBox("Mostrar apenas estoque baixo")
        
        self.btn_export = QPushButton("Exportar Inventário (PDF)")
        self.btn_export.clicked.connect(self.export_inventory_pdf)

        self.btn_print_label_selected = QPushButton("Imprimir etiqueta cód. barras")
        self.btn_print_label_selected.clicked.connect(self.print_qrcode_label_selected)

        self.btn_print_label_all = QPushButton("Imprimir etiquetas em lote")
        self.btn_print_label_all.clicked.connect(self.print_qrcode_label_all)

        self.btn_barcode_list = QPushButton("Lista códigos (PDF)")
        self.btn_barcode_list.clicked.connect(self.export_barcode_list_pdf)

        self.btn_export.setStyleSheet("background-color: #34495e; color: white; padding: 10px;")
        
        tools.addWidget(self.search_bar, stretch=2)
        tools.addWidget(self.check_low_stock)
        tools.addStretch()
        tools.addWidget(self.btn_print_label_selected)
        tools.addWidget(self.btn_print_label_all)
        tools.addWidget(self.btn_barcode_list)
        tools.addWidget(self.btn_export)
        layout.addLayout(tools)

        # --- TABELA DE ESTOQUE ---
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "SKU", "Código barras", "Produto", "Categoria", "Mínimo", "Atual", "Status Visual"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                color: #111827;
                gridline-color: #d1d5db;
                border: 1px solid #334155;
                border-radius: 8px;
                selection-background-color: #dbeafe;
                selection-color: #0f172a;
            }
            QTableWidget::item {
                color: #111827;
                padding: 4px 6px;
            }
            QHeaderView::section {
                background-color: #0f172a;
                color: #f8fafc;
                font-weight: 700;
                border: none;
                padding: 6px 8px;
            }
        """)
        layout.addWidget(self.table)

    def _connect_events(self):
        self.search_bar.textChanged.connect(self.apply_filters)
        self.check_low_stock.stateChanged.connect(self.apply_filters)
        if self.bus:
            self.bus.products_changed.connect(self.refresh_data)
            self.bus.stock_changed.connect(self.refresh_data)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_data()

    def create_kpi_card(self, title, value, color):
        card = QFrame()
        card.setStyleSheet(f"background-color: white; border-radius: 10px; border-bottom: 4px solid {color};")
        card.setMinimumHeight(100)
        lay = QVBoxLayout(card)
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #7f8c8d; font-size: 13px; font-weight: bold; border: none;")
        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: bold; border: none;")
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_v)
        return card

    def add_inventory_row(self, sku, barcode, name, cat, min_q, current_q):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(sku))
        self.table.setItem(row, 1, QTableWidgetItem(barcode))
        self.table.setItem(row, 2, QTableWidgetItem(name))
        self.table.setItem(row, 3, QTableWidgetItem(cat))
        self.table.setItem(row, 4, QTableWidgetItem(str(min_q)))
        self.table.setItem(row, 5, QTableWidgetItem(str(current_q)))
        
        # Barra de Progresso Visual do Estoque
        progress = QProgressBar()
        progress.setMaximum(min_q * 2) # Exemplo de escala
        progress.setValue(current_q)
        progress.setTextVisible(False)
        
        if current_q <= min_q:
            progress.setStyleSheet("QProgressBar::chunk { background-color: #e74c3c; }")
        else:
            progress.setStyleSheet("QProgressBar::chunk { background-color: #2ecc71; }")
            
        self.table.setCellWidget(row, 6, progress)

    def refresh_data(self):
        try:
            self._products = self.client.list_products()
            self._refresh_kpis(self._products)
            self.apply_filters()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao atualizar estoque:\n{e}")

    def _refresh_kpis(self, products):
        total = len(products)
        critical = sum(1 for p in products if int(p.get("stock_qty", 0) or 0) <= int(p.get("min_stock", 0) or 0))
        total_value = sum(float(p.get("price", 0.0) or 0.0) * float(p.get("stock_qty", 0.0) or 0.0) for p in products)

        self.card_total.layout().itemAt(1).widget().setText(f"{total:,}".replace(",", "."))
        self.card_critical.layout().itemAt(1).widget().setText(str(critical))
        value_brl = f"R$ {total_value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        self.card_value.layout().itemAt(1).widget().setText(value_brl)

    def apply_filters(self):
        term = self.search_bar.text().strip().lower()
        only_low = self.check_low_stock.isChecked()

        self.table.setRowCount(0)
        for p in self._products:
            name = str(p.get("name") or "")
            sku = str(p.get("sku") or "")
            barcode = str(p.get("barcode") or "")
            category = str(p.get("type") or "Produto")
            min_q = int(p.get("min_stock", 0) or 0)
            current_q = int(p.get("stock_qty", 0) or 0)

            haystack = f"{name} {sku} {barcode} {category}".lower()
            if term and term not in haystack:
                continue
            if only_low and current_q > min_q:
                continue

            self.add_inventory_row(sku or "-", barcode or "-", name, category, max(min_q, 1), current_q)

    def export_inventory_pdf(self):
        try:
            rows = []
            for p in self._products:
                rows.append((
                    p.get("id"),
                    p.get("name") or "",
                    float(p.get("cost_price", 0.0) or 0.0),
                    float(p.get("price", 0.0) or 0.0),
                    int(p.get("stock_qty", 0) or 0),
                    int(p.get("min_stock", 0) or 0),
                ))
            path = PDFGenerator.gerar_inventario_pdf(rows)
            QMessageBox.information(self, "Inventário exportado", f"Arquivo gerado:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao exportar inventário:\n{e}")

    @staticmethod
    def _barcode_value(product: dict) -> str:
        return str(product.get("barcode") or product.get("sku") or product.get("id") or "").strip()

    @staticmethod
    def _draw_linear_barcode(c: canvas.Canvas, value: str, x: float, y: float, max_w: float, bar_h: float):
        value = str(value or "").strip()
        if not value:
            return

        if value.isdigit() and len(value) == 13:
            barcode = createBarcodeDrawing(
                "EAN13",
                value=value,
                barHeight=bar_h,
                barWidth=BARCODE_TARGET_BAR_WIDTH_MM * mm,
            )
        elif value.isdigit() and len(value) == 8:
            barcode = createBarcodeDrawing(
                "EAN8",
                value=value,
                barHeight=bar_h,
                barWidth=BARCODE_TARGET_BAR_WIDTH_MM * mm,
            )
        else:
            barcode = None
            for bar_width_mm in (0.65, 0.60, 0.55, 0.50, 0.45, 0.40, 0.35, 0.33):
                bar_width = bar_width_mm * mm
                candidate = code128.Code128(value, barHeight=bar_h, barWidth=bar_width)
                if candidate.width <= max_w:
                    barcode = candidate
                    break
            if barcode is None:
                barcode = code128.Code128(
                    value,
                    barHeight=bar_h,
                    barWidth=BARCODE_MIN_BAR_WIDTH_MM * mm,
                )

        barcode_x = x + max((max_w - barcode.width) / 2, 0)
        barcode.drawOn(c, barcode_x, y)

    def _generate_barcode_list_pdf(self, products: list[dict], output_file: str) -> str:
        c = canvas.Canvas(output_file, pagesize=A4)
        page_w, page_h = A4
        margin = 12 * mm
        y = page_h - margin

        def draw_header():
            nonlocal y
            c.setFont("Helvetica-Bold", 13)
            c.drawString(margin, y, "Lista de códigos de barras")
            y -= 8 * mm
            c.setFont("Helvetica", 8)
            c.drawString(margin, y, datetime.now().strftime("Gerado em %d/%m/%Y %H:%M"))
            y -= 8 * mm

        draw_header()
        for product in products:
            value = self._barcode_value(product)
            if not value:
                continue

            row_h = 48 * mm
            if y - row_h < margin:
                c.showPage()
                y = page_h - margin
                draw_header()

            name = str(product.get("name") or "")[:70]
            sku = str(product.get("sku") or "-")
            c.setFont("Helvetica-Bold", 8)
            c.drawString(margin, y, name)
            c.setFont("Helvetica", 7)
            c.drawString(margin, y - 4 * mm, f"SKU: {sku} | Código: {value}")

            self._draw_linear_barcode(c, value, margin, y - 39 * mm, page_w - 2 * margin, 30 * mm)
            y -= row_h

        c.save()
        return str(Path(output_file).resolve())

    def export_barcode_list_pdf(self):
        products = [p for p in self._products if self._barcode_value(p)]
        if not products:
            QMessageBox.warning(self, "Códigos de barras", "Não há produtos com SKU ou código de barras para exportar.")
            return

        default_name = f"Lista_Codigos_Barras_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        output, _ = QFileDialog.getSaveFileName(self, "Salvar lista de códigos", default_name, "PDF (*.pdf)")
        if not output:
            return
        try:
            path = self._generate_barcode_list_pdf(products, output)
            QMessageBox.information(self, "Lista gerada", f"PDF gerado:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao gerar lista de códigos:\n{e}")

    def _selected_product(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        sku = self.table.item(row, 0).text()
        name = self.table.item(row, 2).text()
        for p in self._products:
            if (p.get("sku") or "-") == sku and (p.get("name") or "") == name:
                return p
        return None

    def _product_by_id(self, product_id):
        try:
            target_id = int(product_id)
        except Exception:
            return None
        for product in self._products:
            try:
                if int(product.get("id")) == target_id:
                    return product
            except Exception:
                continue
        return None

    @staticmethod
    def _qrcode_payload(product: dict) -> str:
        pid = product.get("id")
        sku = product.get("sku") or ""
        name = product.get("name") or ""
        barcode = product.get("barcode") or ""
        return f"ID:{pid}|SKU:{sku}|NOME:{name}|BARCODE:{barcode}"

    def _draw_label(self, c: canvas.Canvas, x: float, y: float, w: float, h: float, product: dict):
        barcode_value = self._barcode_value(product)
        padding = LABEL_PADDING_MM * mm
        qr_size = LABEL_QR_SIZE_MM * mm
        barcode_h = LABEL_BARCODE_HEIGHT_MM * mm

        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + padding, y + h - 7 * mm, (product.get("name") or "")[:36])
        c.setFont("Helvetica", 8)
        c.drawString(x + padding, y + h - 12 * mm, f"SKU: {product.get('sku') or '-'}")
        c.drawString(x + padding, y + h - 17 * mm, f"R$ {float(product.get('price', 0.0) or 0.0):.2f}")

        qr_widget = qr.QrCodeWidget(self._qrcode_payload(product))
        bounds = qr_widget.getBounds()
        sx = qr_size / (bounds[2] - bounds[0])
        sy = qr_size / (bounds[3] - bounds[1])
        drawing = Drawing(qr_size, qr_size, transform=[sx, 0, 0, sy, 0, 0])
        drawing.add(qr_widget)
        renderPDF.draw(drawing, c, x + w - qr_size - padding, y + h - qr_size - 5 * mm)

        if barcode_value:
            self._draw_linear_barcode(
                c,
                barcode_value,
                x + padding,
                y + 10 * mm,
                w - 2 * padding,
                barcode_h,
            )
            c.setFont("Helvetica", 9)
            c.drawCentredString(x + w / 2, y + 5 * mm, barcode_value[:36])

    def _generate_qrcode_labels_pdf(self, products: list[dict], output_file: str) -> str:
        c = canvas.Canvas(output_file, pagesize=A4)
        page_w, page_h = A4
        label_w = LABEL_WIDTH_MM * mm
        label_h = LABEL_HEIGHT_MM * mm
        margin_x = 5 * mm
        margin_y = 5 * mm
        gap_x = 5 * mm
        gap_y = 5 * mm
        cols = int((page_w - 2 * margin_x + gap_x) // (label_w + gap_x))
        rows = int((page_h - 2 * margin_y + gap_y) // (label_h + gap_y))

        per_page = max(cols * rows, 1)
        for idx, p in enumerate(products):
            pos = idx % per_page
            col = pos % cols
            row = pos // cols
            x = margin_x + col * (label_w + gap_x)
            y = page_h - margin_y - (row + 1) * label_h - row * gap_y
            self._draw_label(c, x, y, label_w, label_h, p)
            if (idx + 1) % per_page == 0 and (idx + 1) < len(products):
                c.showPage()
        c.save()
        return str(Path(output_file).resolve())

    def _print_qrcode_label_product(self, product: dict):
        default_name = f"Etiqueta_Codigo_Barras_{(product.get('sku') or 'produto')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        output, _ = QFileDialog.getSaveFileName(self, "Salvar etiqueta de código de barras", default_name, "PDF (*.pdf)")
        if not output:
            return
        try:
            path = self._generate_qrcode_labels_pdf([product], output)
            QMessageBox.information(self, "Etiqueta gerada", f"PDF gerado:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao gerar etiqueta:\n{e}")

    def print_qrcode_label_selected(self):
        product = self._selected_product()
        if not product:
            QMessageBox.warning(self, "Atenção", "Selecione um item na tabela para imprimir a etiqueta.")
            return
        self._print_qrcode_label_product(product)

    def print_qrcode_label_for_product_id(self, product_id):
        product = self._product_by_id(product_id)
        if not product:
            self.refresh_data()
            product = self._product_by_id(product_id)
        if not product:
            QMessageBox.warning(self, "Etiqueta", "Produto não encontrado para imprimir a etiqueta.")
            return
        self._print_qrcode_label_product(product)

    def print_qrcode_label_all(self):
        if not self._products:
            QMessageBox.warning(self, "Atenção", "Não há produtos para gerar etiquetas.")
            return
        default_name = f"Etiquetas_Codigo_Barras_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        output, _ = QFileDialog.getSaveFileName(self, "Salvar etiquetas de código de barras", default_name, "PDF (*.pdf)")
        if not output:
            return
        try:
            path = self._generate_qrcode_labels_pdf(self._products, output)
            QMessageBox.information(self, "Etiquetas geradas", f"PDF gerado:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao gerar etiquetas:\n{e}")
