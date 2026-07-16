from __future__ import annotations
import os
import sqlite3
from datetime import datetime

from PySide6.QtCore import QMarginsF, QRect, QSizeF, Qt
from PySide6.QtGui import QFont, QImage, QPageLayout, QPageSize, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame, QMessageBox, QInputDialog, QComboBox,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QFileDialog, QSpinBox, QGroupBox
)

from app.core.auth import current_session
from app.core.config import settings
from app.core.qr_code import make_qr_matrix
from app.utils.audit_logger import AuditLogger
from app.utils.finance_engine import FinanceEngine
from app.utils.pdf_generator import gerar_pdf_os
from app.utils.quality_engine import QualityEngine


SHIPPING_LABEL_WIDTH_MM = 100
SHIPPING_LABEL_HEIGHT_MM = 150
SHIPPING_LABEL_MARGIN_MM = 5
SHIPPING_LABEL_SAFE_SCALE_X = 0.92
SHIPPING_LABEL_SAFE_SCALE_Y = 0.98


class ShippingLabelDialog(QDialog):
    def __init__(self, parent=None, order: dict | None = None):
        super().__init__(parent)
        order = order or {}
        self.setWindowTitle("Etiqueta de Expedição")
        self.setMinimumWidth(520)

        form = QFormLayout(self)
        self.ed_recipient = QLineEdit(str(order.get("shipping_recipient") or order.get("customer_name") or ""))
        self.ed_phone = QLineEdit(str(order.get("shipping_phone") or ""))
        self.ed_address = QLineEdit(str(order.get("shipping_address") or ""))
        self.ed_city = QLineEdit(str(order.get("shipping_city") or ""))
        self.ed_state = QLineEdit(str(order.get("shipping_state") or ""))
        self.ed_zip = QLineEdit(str(order.get("shipping_zip") or ""))
        self.ed_carrier = QLineEdit(str(order.get("shipping_carrier") or ""))
        self.ed_tracking = QLineEdit(str(order.get("tracking_code") or ""))
        self.sp_packages = QSpinBox()
        self.sp_packages.setRange(1, 999)
        self.sp_packages.setValue(max(1, int(order.get("package_count") or 1)))
        self.ed_notes = QLineEdit(str(order.get("shipping_notes") or order.get("item_description") or ""))

        self.ed_recipient.setPlaceholderText("Nome do destinatário")
        self.ed_phone.setPlaceholderText("Telefone do destinatário")
        self.ed_address.setPlaceholderText("Rua, número, bairro, complemento")
        self.ed_city.setPlaceholderText("Cidade")
        self.ed_state.setPlaceholderText("UF")
        self.ed_zip.setPlaceholderText("CEP")
        self.ed_carrier.setPlaceholderText("Transportadora / Correios / Motoboy")
        self.ed_tracking.setPlaceholderText("Código de rastreio ou interno")
        self.ed_notes.setPlaceholderText("Observações, item, volume, conferência")

        form.addRow("Destinatário:", self.ed_recipient)
        form.addRow("Telefone:", self.ed_phone)
        form.addRow("Endereço:", self.ed_address)
        form.addRow("Cidade:", self.ed_city)
        form.addRow("UF:", self.ed_state)
        form.addRow("CEP:", self.ed_zip)
        form.addRow("Transportadora:", self.ed_carrier)
        form.addRow("Rastreio:", self.ed_tracking)
        form.addRow("Volumes:", self.sp_packages)
        form.addRow("Observações:", self.ed_notes)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Salvar e imprimir")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> dict:
        return {
            "shipping_recipient": self.ed_recipient.text().strip(),
            "shipping_phone": self.ed_phone.text().strip(),
            "shipping_address": self.ed_address.text().strip(),
            "shipping_city": self.ed_city.text().strip(),
            "shipping_state": self.ed_state.text().strip().upper()[:2],
            "shipping_zip": self.ed_zip.text().strip(),
            "shipping_carrier": self.ed_carrier.text().strip(),
            "tracking_code": self.ed_tracking.text().strip(),
            "package_count": int(self.sp_packages.value()),
            "shipping_notes": self.ed_notes.text().strip(),
        }


class OrdersPage(QWidget):
    ORDER_STATUS_OPTIONS = [
        "Aguardando pagamento",
        "Em separação",
        "Em transporte",
        "Entregue ao cliente",
    ]

    ITEM_TYPES = ["Veículo", "Celular", "Máquina", "Equipamento", "Vidro", "Perfil de Alumínio", "Outro"]
    METER_ITEM_TYPES = {"Vidro", "Perfil de Alumínio"}
    QUOTE_UNIT_FIXED = "unidade"
    QUOTE_UNIT_METER = "m"

    def __init__(self, bus=None, go_home_callback=None):
        super().__init__()
        self.bus = bus
        self.go_home_callback = go_home_callback
        self._status_signal_block = False
        self._db_path = settings.db_file_path
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)

        header = QFrame()
        header.setStyleSheet("background-color: #2c3e50; border-radius: 5px;")
        header.setFixedHeight(60)
        h_layout = QHBoxLayout(header)

        lbl = QLabel("📋 GESTÃO DE ORÇAMENTOS & PEDIDOS (B2B) - COTAÇÃO EM METROS")
        lbl.setStyleSheet("color: white; font-weight: bold; font-size: 16px;")
        h_layout.addWidget(lbl)
        h_layout.addStretch()

        btn_new = QPushButton("➕ Novo Orçamento")
        btn_new.setStyleSheet("background-color: #27ae60; color: white; padding: 8px; font-weight: bold;")
        btn_new.clicked.connect(self.new_order)
        h_layout.addWidget(btn_new)

        btn_print_quote = QPushButton("🖨️ Imprimir Orçamento")
        btn_print_quote.setStyleSheet("background-color: #8e44ad; color: white; padding: 8px; font-weight: bold;")
        btn_print_quote.clicked.connect(self.print_selected_quote)
        h_layout.addWidget(btn_print_quote)

        btn_shipping_label = QPushButton("🏷️ Etiqueta Expedição")
        btn_shipping_label.setStyleSheet("background-color: #0f766e; color: white; padding: 8px; font-weight: bold;")
        btn_shipping_label.clicked.connect(self.print_shipping_label)
        h_layout.addWidget(btn_shipping_label)

        btn_home = QPushButton("🏠 Voltar para Home")
        btn_home.setStyleSheet("background-color: #34495e; color: white; padding: 8px; font-weight: bold;")
        btn_home.clicked.connect(self.go_home)
        h_layout.addWidget(btn_home)
        layout.addWidget(header)

        self.table = QTableWidget()
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels(["Número", "Cliente", "Data", "Valor Total", "Status", "Item", "Cotação", "OS", "Financeiro"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self.populate_order_details)
        layout.addWidget(self.table)

        detail = QFrame()
        detail_l = QHBoxLayout(detail)
        self.lbl_photo = QLabel("Sem foto")
        self.lbl_photo.setFixedSize(120, 120)
        self.lbl_photo.setAlignment(Qt.AlignCenter)
        self.lbl_photo.setStyleSheet("border:1px solid #cbd5e1; border-radius:8px;")
        detail_l.addWidget(self.lbl_photo)
        self.lbl_details = QLabel("Selecione um pedido para ver detalhes do item.")
        self.lbl_details.setWordWrap(True)
        detail_l.addWidget(self.lbl_details, 1)
        layout.addWidget(detail)

        self._ensure_orders_table()
        self._seed_orders_if_empty()
        self.load_orders()

    def _connect(self):
        return sqlite3.connect(self._db_path)

    @staticmethod
    def _parse_decimal_br(value: str) -> float:
        text = str(value or "").strip().replace("R$", "").replace(" ", "")
        if not text:
            raise ValueError("valor vazio")
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        return float(text)

    @staticmethod
    def _format_decimal_br(value: float, decimals: int = 2) -> str:
        formatted = f"{float(value):,.{decimals}f}"
        return formatted.replace(",", "X").replace(".", ",").replace("X", ".")

    @classmethod
    def _format_currency_br(cls, value: float) -> str:
        return f"R$ {cls._format_decimal_br(value)}"

    @staticmethod
    def _normalize_quote_unit(value) -> str:
        return OrdersPage.QUOTE_UNIT_METER if str(value or "").strip() == OrdersPage.QUOTE_UNIT_METER else OrdersPage.QUOTE_UNIT_FIXED

    @classmethod
    def _is_meter_quote(cls, quote_unit) -> bool:
        return cls._normalize_quote_unit(quote_unit) == cls.QUOTE_UNIT_METER

    @classmethod
    def _quote_measurement_text(cls, meta: dict) -> str:
        if not cls._is_meter_quote(meta.get("quote_unit")):
            return ""
        quantity = float(meta.get("quantity_value") or 0)
        unit_price = float(meta.get("unit_price") or 0)
        total = quantity * unit_price
        return (
            f"Cotação: {cls._format_decimal_br(quantity, 3)} m x "
            f"{cls._format_currency_br(unit_price)}/m = {cls._format_currency_br(total)}"
        )

    def _ensure_orders_table(self):
        conn = self._connect()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL,
                order_date TEXT NOT NULL,
                total_value TEXT NOT NULL,
                status TEXT NOT NULL,
                item_type TEXT,
                item_description TEXT,
                vehicle_info TEXT,
                phone_info TEXT,
                photo_path TEXT,
                os_number TEXT,
                quote_unit TEXT NOT NULL DEFAULT 'unidade',
                quantity_value REAL NOT NULL DEFAULT 1,
                unit_price REAL NOT NULL DEFAULT 0
            )
            """
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(orders)").fetchall()}
        if "item_type" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN item_type TEXT")
        if "item_description" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN item_description TEXT")
        if "vehicle_info" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN vehicle_info TEXT")
        if "phone_info" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN phone_info TEXT")
        if "photo_path" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN photo_path TEXT")
        if "os_number" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN os_number TEXT")
        quote_columns = {
            "quote_unit": "TEXT NOT NULL DEFAULT 'unidade'",
            "quantity_value": "REAL NOT NULL DEFAULT 1",
            "unit_price": "REAL NOT NULL DEFAULT 0",
        }
        for col, ddl in quote_columns.items():
            if col not in cols:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
        shipping_columns = {
            "shipping_recipient": "TEXT",
            "shipping_phone": "TEXT",
            "shipping_address": "TEXT",
            "shipping_city": "TEXT",
            "shipping_state": "TEXT",
            "shipping_zip": "TEXT",
            "shipping_carrier": "TEXT",
            "tracking_code": "TEXT",
            "shipping_notes": "TEXT",
            "package_count": "INTEGER NOT NULL DEFAULT 1",
        }
        for col, ddl in shipping_columns.items():
            if col not in cols:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
        conn.commit()
        conn.close()

    def _seed_orders_if_empty(self):
        conn = self._connect()
        row = conn.execute("SELECT COUNT(*) FROM orders").fetchone()
        count = int(row[0] if row else 0)
        if count == 0:
            rows = [
                ("ORD-8821", "Usina Bela Vista S/A", "13/02/2026", "R$ 12.500,00", "Aguardando pagamento", "Equipamento", "", "", "", "", ""),
                ("ORD-9042", "Transportadora Silva", "12/02/2026", "R$ 3.200,00", "Em separação", "Veículo", "", "Caminhão 3/4", "", "", ""),
            ]
            conn.executemany(
                """
                INSERT INTO orders (
                    order_number, customer_name, order_date, total_value, status,
                    item_type, item_description, vehicle_info, phone_info, photo_path, os_number
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
        conn.close()

    def load_orders(self):
        conn = self._connect()
        rows = conn.execute(
            """
            SELECT order_number, customer_name, order_date, total_value, status,
                   item_type, item_description, vehicle_info, phone_info, photo_path, os_number,
                   shipping_recipient, shipping_phone, shipping_address, shipping_city,
                   shipping_state, shipping_zip, shipping_carrier, tracking_code,
                   shipping_notes, package_count, quote_unit, quantity_value, unit_price
            FROM orders
            ORDER BY id DESC
            """
        ).fetchall()
        conn.close()

        self._status_signal_block = True
        self.table.setRowCount(0)
        for r, data in enumerate(rows):
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(data[0] or "")))
            self.table.setItem(r, 1, QTableWidgetItem(str(data[1] or "")))
            self.table.setItem(r, 2, QTableWidgetItem(str(data[2] or "")))
            self.table.setItem(r, 3, QTableWidgetItem(str(data[3] or "")))
            quote_unit = self._normalize_quote_unit(data[21] if len(data) > 21 else "")
            quantity_value = float(data[22] or 1) if len(data) > 22 else 1.0
            unit_price = float(data[23] or 0) if len(data) > 23 else 0.0
            item_label = str(data[5] or "")
            quote_label = "Valor fechado"
            if self._is_meter_quote(quote_unit):
                item_label = f"{item_label} ({self._format_decimal_br(quantity_value, 3)} m)"
                quote_label = f"{self._format_decimal_br(quantity_value, 3)} m x {self._format_currency_br(unit_price)}/m"
            self.table.setItem(r, 5, QTableWidgetItem(item_label))
            self.table.setItem(r, 6, QTableWidgetItem(quote_label))

            status_combo = QComboBox()
            status_combo.addItems(self.ORDER_STATUS_OPTIONS)
            if data[4] in self.ORDER_STATUS_OPTIONS:
                status_combo.setCurrentText(data[4])
            status_combo.currentTextChanged.connect(lambda status, row=r: self.on_status_changed(row, status))
            self.table.setCellWidget(r, 4, status_combo)

            os_btn = QPushButton(str(data[10] or "Gerar OS"))
            os_btn.clicked.connect(lambda _, row=r: self.generate_os_for_order(row))
            self.table.setCellWidget(r, 7, os_btn)

            btn_invoice = QPushButton("🚀 FATURAR")
            if current_session.has_permission("gerente"):
                btn_invoice.setEnabled(True)
                btn_invoice.setStyleSheet("background-color: #2980b9; color: white; font-weight: bold;")
                btn_invoice.setToolTip("Clique para processar o faturamento B2B.")
            else:
                btn_invoice.setEnabled(False)
                btn_invoice.setToolTip("Apenas gerentes ou admins podem faturar pedidos.")
                btn_invoice.setStyleSheet("background-color: #bdc3c7; color: #7f8c8d;")
            btn_invoice.clicked.connect(lambda _, row=r: self.faturar_pedido(row))
            self.table.setCellWidget(r, 8, btn_invoice)

            self.table.item(r, 0).setData(
                Qt.UserRole,
                {
                    "item_type": data[5] or "",
                    "item_description": data[6] or "",
                    "vehicle_info": data[7] or "",
                    "phone_info": data[8] or "",
                    "photo_path": data[9] or "",
                    "os_number": data[10] or "",
                    "shipping_recipient": data[11] or "",
                    "shipping_phone": data[12] or "",
                    "shipping_address": data[13] or "",
                    "shipping_city": data[14] or "",
                    "shipping_state": data[15] or "",
                    "shipping_zip": data[16] or "",
                    "shipping_carrier": data[17] or "",
                    "tracking_code": data[18] or "",
                    "shipping_notes": data[19] or "",
                    "package_count": int(data[20] or 1),
                    "quote_unit": quote_unit,
                    "quantity_value": quantity_value,
                    "unit_price": unit_price,
                },
            )
        self._status_signal_block = False
        self.populate_order_details()

    def on_status_changed(self, row_index: int, new_status: str):
        if self._status_signal_block:
            return
        numero = self.table.item(row_index, 0).text() if self.table.item(row_index, 0) else f"Linha {row_index + 1}"
        try:
            conn = self._connect()
            conn.execute("UPDATE orders SET status = ? WHERE order_number = ?", (new_status, numero))
            conn.commit()
            conn.close()
        except Exception as e:
            QMessageBox.warning(self, "Pedidos", f"Falha ao salvar status: {e}")
        AuditLogger.log("PEDIDO_STATUS", f"{numero} -> {new_status}", level="INFO")

    def populate_order_details(self):
        row = self.table.currentRow()
        if row < 0 or not self.table.item(row, 0):
            self.lbl_details.setText("Selecione um pedido para ver detalhes do item.")
            self.lbl_photo.setPixmap(QPixmap())
            self.lbl_photo.setText("Sem foto")
            return
        meta = self.table.item(row, 0).data(Qt.UserRole) or {}
        info_lines = [
            f"Descrição: {meta.get('item_description','-')}",
            f"Veículo: {meta.get('vehicle_info','-')}",
            f"Celular: {meta.get('phone_info','-')}",
        ]
        measurement = self._quote_measurement_text(meta)
        if measurement:
            info_lines.append(measurement)
        info_lines.append(f"OS vinculada: {meta.get('os_number','-') or '-'}")
        info = "\n".join(info_lines)
        self.lbl_details.setText(info)
        path = (meta.get("photo_path") or "").strip()
        pix = QPixmap(path) if path else QPixmap()
        if not pix.isNull():
            self.lbl_photo.setText("")
            self.lbl_photo.setPixmap(pix.scaled(110, 110, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.lbl_photo.setPixmap(QPixmap())
            self.lbl_photo.setText("Sem foto")

    def _pick_photo(self, target_line_edit: QLineEdit):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar foto do item",
            "",
            "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if path:
            target_line_edit.setText(path)

    def generate_os_for_order(self, row_index: int):
        if row_index < 0 or not self.table.item(row_index, 0):
            return
        order_number = self.table.item(row_index, 0).text()
        meta = self.table.item(row_index, 0).data(Qt.UserRole) or {}
        if meta.get("os_number"):
            QMessageBox.information(self, "OS", f"Pedido já vinculado à OS {meta.get('os_number')}.")
            return
        os_number = f"OS-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        try:
            conn = self._connect()
            conn.execute("UPDATE orders SET os_number = ? WHERE order_number = ?", (os_number, order_number))
            conn.commit()
            conn.close()
            self.load_orders()
            QMessageBox.information(self, "OS", f"OS {os_number} vinculada ao pedido {order_number}.")
        except Exception as e:
            QMessageBox.critical(self, "OS", f"Falha ao vincular OS: {e}")

    def faturar_pedido(self, row_index):
        try:
            cliente = self.table.item(row_index, 1).text()
            valor_texto = self.table.item(row_index, 3).text()
            valor_total = float(valor_texto.replace("R$ ", "").replace(".", "").replace(",", "."))

            lote, ok_lote = QInputDialog.getText(self, "Controle de Qualidade", f"Informe o LOTE para o faturamento de {cliente}:")
            if not ok_lote or not lote:
                QMessageBox.warning(self, "Erro", "O número do lote é obrigatório para faturamento industrial.")
                return

            if not QualityEngine.is_lote_aprovado(lote):
                QMessageBox.critical(
                    self,
                    "BLOQUEIO FISCAL",
                    f"❌ O lote <b>{lote}</b> não foi aprovado pelo Laboratório!<br><br>"
                    "O faturamento foi bloqueado por questões de segurança e qualidade.",
                )
                AuditLogger.log("BLOQUEIO_QUALIDADE", f"Tentativa de faturar lote reprovado/pendente: {lote} para {cliente}", level="CRITICAL")
                return

            prazos = ["À Vista", "30 dias", "30/60 dias", "30/60/90 dias"]
            prazo, ok = QInputDialog.getItem(self, "Faturamento B2B", f"Lote {lote} Aprovado! Selecione o prazo:", prazos, 0, False)
            if ok and prazo:
                num_parcelas = 1 if "Vista" in prazo else len(prazo.split('/'))
                parcelas = FinanceEngine.gerar_parcelas(valor_total, num_parcelas)
                resumo = f"<b>Confirmar faturamento para {cliente}?</b><br>Lote: {lote}<br><br>"
                for p in parcelas:
                    resumo += f"📅 {p['vencimento']} - R$ {p['valor']:.2f}<br>"
                if QMessageBox.question(self, "Financeiro", resumo) == QMessageBox.Yes:
                    self.processar_faturamento_final(cliente, valor_total, parcelas)
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha no processo: {e}")

    def processar_faturamento_final(self, cliente, total, parcelas):
        QMessageBox.information(self, "OK", f"Faturamento de R$ {total:.2f} concluído!")
        if self.bus:
            self.bus.publish("sale_finalized")
        AuditLogger.log("FATURAMENTO", f"Pedido faturado para {cliente} no valor de R$ {total:.2f}", level="CRITICAL")

    def generate_quote_pdf(self, row_index):
        try:
            cliente_nome = self.table.item(row_index, 1).text()
            valor_total = self.table.item(row_index, 3).text()
            meta = self.table.item(row_index, 0).data(Qt.UserRole) or {}
            item_tipo = meta.get("item_type") or (self.table.item(row_index, 5).text() if self.table.item(row_index, 5) else "Item")
            item_desc = (meta.get("item_description") or "").strip()
            photo_path = (meta.get("photo_path") or "").strip()
            total_float = self._parse_decimal_br(valor_total)
            quantity = 1.0
            unit_price = total_float
            unit = ""
            if self._is_meter_quote(meta.get("quote_unit")):
                quantity = float(meta.get("quantity_value") or 0)
                unit_price = float(meta.get("unit_price") or 0)
                unit = "m"
                if quantity > 0 and unit_price <= 0:
                    unit_price = total_float / quantity
            empresa = {"razao_social": "FTHEC ERP Enterprise", "cnpj": "00.000.000/0001-00", "telefone": "(16) 9999-9999"}
            itens = [{
                "nome": item_tipo or "Item/Serviço",
                "qtd": quantity,
                "preco": unit_price,
                "unidade": unit,
                "descricao": item_desc,
                "foto": photo_path,
            }]
            path = gerar_pdf_os(empresa, {"nome": cliente_nome}, itens)
            if path:
                os.startfile(os.path.abspath(path))
        except Exception as e:
            QMessageBox.critical(self, "Erro PDF", str(e))

    def print_selected_quote(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Orçamento", "Selecione um orçamento/pedido para imprimir.")
            return
        self.generate_quote_pdf(row)

    def _selected_order_number(self) -> str | None:
        row = self.table.currentRow()
        if row < 0 or not self.table.item(row, 0):
            return None
        return self.table.item(row, 0).text().strip()

    def _fetch_order(self, order_number: str) -> dict:
        self._ensure_orders_table()
        conn = self._connect()
        row = conn.execute(
            """
            SELECT order_number, customer_name, order_date, total_value, status,
                   item_type, item_description, vehicle_info, phone_info, photo_path, os_number,
                   shipping_recipient, shipping_phone, shipping_address, shipping_city,
                   shipping_state, shipping_zip, shipping_carrier, tracking_code,
                   shipping_notes, package_count, quote_unit, quantity_value, unit_price
              FROM orders
             WHERE order_number = ?
            """,
            (order_number,),
        ).fetchone()
        if not row:
            conn.close()
            return {}

        person_phone = ""
        try:
            person = conn.execute(
                """
                SELECT phone
                  FROM people
                 WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
                 LIMIT 1
                """,
                (row[1] or "",),
            ).fetchone()
            person_phone = str(person[0] or "") if person else ""
        except Exception:
            person_phone = ""
        conn.close()

        keys = [
            "order_number", "customer_name", "order_date", "total_value", "status",
            "item_type", "item_description", "vehicle_info", "phone_info", "photo_path", "os_number",
            "shipping_recipient", "shipping_phone", "shipping_address", "shipping_city",
            "shipping_state", "shipping_zip", "shipping_carrier", "tracking_code",
            "shipping_notes", "package_count", "quote_unit", "quantity_value", "unit_price",
        ]
        order = {key: row[idx] for idx, key in enumerate(keys)}
        if not str(order.get("shipping_phone") or "").strip():
            order["shipping_phone"] = person_phone
        if not int(order.get("package_count") or 0):
            order["package_count"] = 1
        return order

    def _save_shipping_data(self, order_number: str, data: dict):
        conn = self._connect()
        conn.execute(
            """
            UPDATE orders
               SET shipping_recipient = ?,
                   shipping_phone = ?,
                   shipping_address = ?,
                   shipping_city = ?,
                   shipping_state = ?,
                   shipping_zip = ?,
                   shipping_carrier = ?,
                   tracking_code = ?,
                   shipping_notes = ?,
                   package_count = ?
             WHERE order_number = ?
            """,
            (
                data.get("shipping_recipient", ""),
                data.get("shipping_phone", ""),
                data.get("shipping_address", ""),
                data.get("shipping_city", ""),
                data.get("shipping_state", ""),
                data.get("shipping_zip", ""),
                data.get("shipping_carrier", ""),
                data.get("tracking_code", ""),
                data.get("shipping_notes", ""),
                int(data.get("package_count") or 1),
                order_number,
            ),
        )
        conn.commit()
        conn.close()

    @staticmethod
    def _qr_image(payload: str, module_px: int = 8, border_modules: int = 3) -> QImage | None:
        try:
            matrix = make_qr_matrix(payload)
        except Exception:
            return None

        module_count = len(matrix) + border_modules * 2
        image_size = module_count * module_px
        image = QImage(image_size, image_size, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)

        painter = QPainter(image)
        try:
            for y, row in enumerate(matrix):
                for x, dark in enumerate(row):
                    if dark:
                        painter.fillRect(
                            (x + border_modules) * module_px,
                            (y + border_modules) * module_px,
                            module_px,
                            module_px,
                            Qt.GlobalColor.black,
                        )
        finally:
            painter.end()
        return image

    @staticmethod
    def _safe_label(value, fallback="-") -> str:
        text = str(value or "").strip()
        return text if text else fallback

    def _shipping_qr_payload(self, data: dict) -> str:
        order_number = self._safe_label(data.get("order_number"), "")
        tracking = self._safe_label(data.get("tracking_code"), "")
        recipient = self._safe_label(data.get("shipping_recipient"), "")
        return f"PEDIDO:{order_number}|RAST:{tracking}|DEST:{recipient}"[:75]

    def _apply_shipping_label_page_setup(self, printer: QPrinter, doc_name: str):
        printer.setDocName(doc_name)
        page_size = QPageSize(
            QSizeF(SHIPPING_LABEL_WIDTH_MM, SHIPPING_LABEL_HEIGHT_MM),
            QPageSize.Millimeter,
            "Etiqueta 100x150mm",
        )
        printer.setPageSize(page_size)
        printer.setPageOrientation(QPageLayout.Portrait)
        printer.setFullPage(True)
        printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)

    def _draw_label_text(
        self,
        painter: QPainter,
        rect: QRect,
        text: str,
        *,
        size: int = 9,
        bold: bool = False,
        align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
    ):
        font = QFont("Segoe UI", size)
        font.setBold(bold)
        painter.setFont(font)
        painter.drawText(rect, int(align | Qt.TextFlag.TextWordWrap), text)

    def _render_shipping_label(self, printer: QPrinter, data: dict):
        painter = QPainter(printer)
        try:
            paper_rect = printer.paperRect(QPrinter.Unit.DevicePixel)
            page_rect = printer.pageRect(QPrinter.Unit.DevicePixel)
            safe_w = max(1, int(page_rect.width() * SHIPPING_LABEL_SAFE_SCALE_X))
            safe_h = max(1, int(page_rect.height() * SHIPPING_LABEL_SAFE_SCALE_Y))
            safe_left = page_rect.left() + int((page_rect.width() - safe_w) / 2)
            safe_top = page_rect.top() + int((page_rect.height() - safe_h) / 2)
            scale_x = safe_w / SHIPPING_LABEL_WIDTH_MM
            scale_y = safe_h / SHIPPING_LABEL_HEIGHT_MM

            def x(mm_value: float) -> int:
                return int(safe_left + mm_value * scale_x)

            def y(mm_value: float) -> int:
                return int(safe_top + mm_value * scale_y)

            def w(mm_value: float) -> int:
                return int(mm_value * scale_x)

            def h(mm_value: float) -> int:
                return int(mm_value * scale_y)

            def rect(left, top, width, height) -> QRect:
                return QRect(x(left), y(top), w(width), h(height))

            painter.fillRect(paper_rect, Qt.GlobalColor.white)
            painter.setPen(QPen(Qt.GlobalColor.black, max(1, w(0.25))))
            painter.drawRect(rect(2, 2, SHIPPING_LABEL_WIDTH_MM - 4, SHIPPING_LABEL_HEIGHT_MM - 4))

            margin = SHIPPING_LABEL_MARGIN_MM
            content_w = SHIPPING_LABEL_WIDTH_MM - margin * 2

            self._draw_label_text(
                painter,
                rect(margin, 5, content_w, 9),
                "ETIQUETA DE EXPEDIÇÃO",
                size=13,
                bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )

            company_name = str(getattr(current_session, "company_name", "") or "").strip() or "FTHEC ERP Enterprise"
            company_doc = str(getattr(current_session, "company_cnpj", "") or "").strip()
            company_address = str(getattr(current_session, "company_address", "") or "").strip()
            company_phone = str(getattr(current_session, "company_phone", "") or "").strip()
            sender_lines = [company_name]
            if company_doc:
                sender_lines.append(f"CNPJ: {company_doc}")
            if company_address:
                sender_lines.append(company_address)
            if company_phone:
                sender_lines.append(f"Contato: {company_phone}")

            painter.drawRect(rect(margin, 17, content_w, 26))
            self._draw_label_text(painter, rect(margin + 2, 19, content_w - 4, 22), "REMETENTE\n" + "\n".join(sender_lines), size=8)

            recipient = self._safe_label(data.get("shipping_recipient") or data.get("customer_name"), "Destinatário não informado")
            address = self._safe_label(data.get("shipping_address"), "Endereço não informado")
            city = self._safe_label(data.get("shipping_city"), "")
            state = self._safe_label(data.get("shipping_state"), "")
            zip_code = self._safe_label(data.get("shipping_zip"), "")
            phone = self._safe_label(data.get("shipping_phone"), "")
            city_state = " / ".join([part for part in (city, state) if part])
            destination_lines = [
                recipient,
                address,
                f"{city_state}   CEP: {zip_code}".strip(),
            ]
            if phone:
                destination_lines.append(f"Telefone: {phone}")

            painter.drawRect(rect(margin, 47, content_w, 48))
            self._draw_label_text(painter, rect(margin + 2, 49, content_w - 4, 7), "DESTINATÁRIO", size=8, bold=True)
            self._draw_label_text(painter, rect(margin + 2, 57, content_w - 4, 35), "\n".join(destination_lines), size=12, bold=True)

            order_number = self._safe_label(data.get("order_number"))
            tracking = self._safe_label(data.get("tracking_code"), "Sem rastreio")
            carrier = self._safe_label(data.get("shipping_carrier"), "Não informado")
            package_count = max(1, int(data.get("package_count") or 1))
            item_type = self._safe_label(data.get("item_type"), "Item")
            notes = self._safe_label(data.get("shipping_notes") or data.get("item_description"), "")
            label_info = (
                f"Pedido: {order_number}\n"
                f"Volumes: {package_count}\n"
                f"Transportadora: {carrier}\n"
                f"Rastreio: {tracking}\n"
                f"Item: {item_type}\n"
                f"Data: {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            )
            painter.drawRect(rect(margin, 100, 58, 33))
            self._draw_label_text(painter, rect(margin + 2, 102, 54, 29), label_info, size=8)

            qr_payload = self._shipping_qr_payload(data)
            qr_image = self._qr_image(qr_payload)
            if qr_image is not None and not qr_image.isNull():
                qr_rect = rect(69, 101, 25, 25)
                painter.drawImage(qr_rect, qr_image.scaled(qr_rect.size(), Qt.AspectRatioMode.KeepAspectRatio))
                self._draw_label_text(
                    painter,
                    rect(66, 128, 31, 6),
                    "QR PEDIDO",
                    size=7,
                    bold=True,
                    align=Qt.AlignmentFlag.AlignCenter,
                )

            if notes:
                painter.drawRect(rect(margin, 137, content_w, 8))
                self._draw_label_text(painter, rect(margin + 2, 138, content_w - 4, 6), f"Obs: {notes}", size=7)
        finally:
            painter.end()

    def print_shipping_label(self):
        order_number = self._selected_order_number()
        if not order_number:
            QMessageBox.warning(self, "Etiqueta de expedição", "Selecione um pedido para imprimir a etiqueta.")
            return

        order = self._fetch_order(order_number)
        if not order:
            QMessageBox.warning(self, "Etiqueta de expedição", "Pedido não encontrado.")
            return

        dlg = ShippingLabelDialog(self, order)
        if dlg.exec() != QDialog.Accepted:
            return

        shipping_data = dlg.values()
        if not shipping_data["shipping_recipient"] or not shipping_data["shipping_address"]:
            QMessageBox.warning(self, "Etiqueta de expedição", "Informe destinatário e endereço antes de imprimir.")
            return

        data = {**order, **shipping_data}
        self._save_shipping_data(order_number, shipping_data)
        self.load_orders()

        if not QPrinterInfo.availablePrinters():
            QMessageBox.warning(self, "Etiqueta de expedição", "Nenhuma impressora instalada foi encontrada.")
            return

        printer = QPrinter(QPrinter.HighResolution)
        self._apply_shipping_label_page_setup(printer, f"etiqueta_expedicao_{order_number}")
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle(f"Etiqueta de expedição - {order_number}")
        preview.resize(900, 700)
        preview.paintRequested.connect(lambda target_printer: self._render_shipping_label(target_printer, data))
        preview.exec()

    def new_order(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Novo Orçamento / Pedido - cotação em metros")
        form = QFormLayout(dlg)

        ed_number = QLineEdit()
        ed_number.setPlaceholderText("Ex: ORD-1001")
        ed_customer = QLineEdit()
        ed_customer.setPlaceholderText("Nome do cliente")
        ed_date = QLineEdit()
        ed_date.setText(datetime.now().strftime("%d/%m/%Y"))
        ed_total = QLineEdit()
        ed_total.setPlaceholderText("Ex: 12500,00")
        cb_status = QComboBox()
        cb_status.addItems(self.ORDER_STATUS_OPTIONS)
        cb_item_type = QComboBox()
        cb_item_type.addItems(self.ITEM_TYPES)
        cb_quote_unit = QComboBox()
        cb_quote_unit.addItem("Valor fechado", self.QUOTE_UNIT_FIXED)
        cb_quote_unit.addItem("Metro (m)", self.QUOTE_UNIT_METER)
        ed_quantity = QLineEdit()
        ed_quantity.setPlaceholderText("Ex: 2,500")
        ed_unit_price = QLineEdit()
        ed_unit_price.setPlaceholderText("Ex: 180,00")
        ed_item_desc = QLineEdit()
        ed_item_desc.setPlaceholderText("Descrição do item")
        ed_vehicle = QLineEdit()
        ed_vehicle.setPlaceholderText("Placa/Modelo (se veículo)")
        ed_phone = QLineEdit()
        ed_phone.setPlaceholderText("Marca/Modelo/IMEI (se celular)")
        ed_photo = QLineEdit()
        ed_photo.setPlaceholderText("Caminho da foto")
        btn_photo = QPushButton("Selecionar foto...")
        btn_photo.clicked.connect(lambda: self._pick_photo(ed_photo))

        def update_meter_fields(*_):
            is_meter = self._is_meter_quote(cb_quote_unit.currentData())
            ed_quantity.setEnabled(is_meter)
            ed_unit_price.setEnabled(is_meter)
            ed_total.setReadOnly(is_meter)
            if is_meter:
                ed_total.setPlaceholderText("Calculado por metros x valor por metro")
                update_total_from_meter()
            else:
                ed_total.setPlaceholderText("Ex: 12500,00")

        def update_total_from_meter(*_):
            if not self._is_meter_quote(cb_quote_unit.currentData()):
                return
            try:
                quantity = self._parse_decimal_br(ed_quantity.text())
                unit_price = self._parse_decimal_br(ed_unit_price.text())
            except Exception:
                ed_total.clear()
                return
            if quantity <= 0 or unit_price <= 0:
                ed_total.clear()
                return
            ed_total.setText(self._format_decimal_br(quantity * unit_price))

        def update_quote_unit_for_item(item_type: str):
            if item_type in self.METER_ITEM_TYPES:
                cb_quote_unit.setCurrentIndex(cb_quote_unit.findData(self.QUOTE_UNIT_METER))

        cb_quote_unit.currentIndexChanged.connect(update_meter_fields)
        cb_item_type.currentTextChanged.connect(update_quote_unit_for_item)
        ed_quantity.textChanged.connect(update_total_from_meter)
        ed_unit_price.textChanged.connect(update_total_from_meter)
        update_meter_fields()

        quote_box = QGroupBox("Cotação por metro (vidro/perfil de alumínio)")
        quote_box.setStyleSheet(
            "QGroupBox { font-weight: bold; border: 1px solid #2563eb; border-radius: 6px; margin-top: 8px; padding-top: 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #93c5fd; }"
        )
        quote_form = QFormLayout(quote_box)
        quote_hint = QLabel("Use Metro (m) para calcular automaticamente: metros x valor por metro.")
        quote_hint.setWordWrap(True)
        quote_form.addRow(quote_hint)
        quote_form.addRow("Cotação:", cb_quote_unit)
        quote_form.addRow("Metros:", ed_quantity)
        quote_form.addRow("Valor por metro (R$/m):", ed_unit_price)
        meter_banner = QLabel("Cotação por metro ativa: selecione Vidro ou Perfil de Alumínio para preencher em metros.")
        meter_banner.setWordWrap(True)
        meter_banner.setStyleSheet("color: #93c5fd; font-weight: bold;")

        form.addRow(meter_banner)
        form.addRow("Número:", ed_number)
        form.addRow("Cliente:", ed_customer)
        form.addRow("Data:", ed_date)
        form.addRow("Valor total (R$):", ed_total)
        form.addRow("Status:", cb_status)
        form.addRow("Tipo do item:", cb_item_type)
        form.addRow(quote_box)
        form.addRow("Descrição item:", ed_item_desc)
        form.addRow("Veículo:", ed_vehicle)
        form.addRow("Celular:", ed_phone)
        ph = QHBoxLayout()
        ph.addWidget(ed_photo)
        ph.addWidget(btn_photo)
        form.addRow("Foto do item:", ph)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)

        if dlg.exec() != QDialog.Accepted:
            return

        order_number = ed_number.text().strip()
        customer = ed_customer.text().strip()
        order_date = ed_date.text().strip()
        total_txt = ed_total.text().strip()
        status = cb_status.currentText().strip()
        item_type = cb_item_type.currentText().strip()
        quote_unit = self._normalize_quote_unit(cb_quote_unit.currentData())
        item_desc = ed_item_desc.text().strip()
        vehicle_info = ed_vehicle.text().strip()
        phone_info = ed_phone.text().strip()
        photo_path = ed_photo.text().strip()

        if not order_number or not customer or not order_date:
            QMessageBox.warning(self, "Pedidos", "Preencha número, cliente e data.")
            return

        try:
            if self._is_meter_quote(quote_unit):
                quantity_value = self._parse_decimal_br(ed_quantity.text())
                unit_price = self._parse_decimal_br(ed_unit_price.text())
                if quantity_value <= 0 or unit_price <= 0:
                    raise ValueError
                total_val = quantity_value * unit_price
            else:
                if not total_txt:
                    raise ValueError
                total_val = self._parse_decimal_br(total_txt)
                quantity_value = 1.0
                unit_price = total_val
        except Exception:
            QMessageBox.warning(self, "Pedidos", "Informe valores válidos. Para cotação por metro, preencha metros e valor por metro.")
            return

        total_value = self._format_currency_br(total_val)
        try:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO orders (
                    order_number, customer_name, order_date, total_value, status,
                    item_type, item_description, vehicle_info, phone_info, photo_path, os_number,
                    quote_unit, quantity_value, unit_price
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_number,
                    customer,
                    order_date,
                    total_value,
                    status,
                    item_type,
                    item_desc,
                    vehicle_info,
                    phone_info,
                    photo_path,
                    "",
                    quote_unit,
                    quantity_value,
                    unit_price,
                ),
            )
            conn.commit()
            conn.close()
            self.load_orders()
            AuditLogger.log("PEDIDO_NOVO", f"{order_number} - {customer} - {total_value}", level="INFO")
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "Pedidos", "Número de pedido já existe.")
        except Exception as e:
            QMessageBox.critical(self, "Pedidos", f"Falha ao salvar pedido: {e}")

    def go_home(self):
        if callable(self.go_home_callback):
            self.go_home_callback()
