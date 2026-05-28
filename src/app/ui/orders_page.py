from __future__ import annotations
import os
import sqlite3
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame, QMessageBox, QInputDialog, QComboBox,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QFileDialog
)

from app.core.auth import current_session
from app.core.config import settings
from app.utils.audit_logger import AuditLogger
from app.utils.finance_engine import FinanceEngine
from app.utils.pdf_generator import gerar_pdf_os
from app.utils.quality_engine import QualityEngine


class OrdersPage(QWidget):
    ORDER_STATUS_OPTIONS = [
        "Aguardando pagamento",
        "Em separação",
        "Em transporte",
        "Entregue ao cliente",
    ]

    ITEM_TYPES = ["Veículo", "Celular", "Máquina", "Equipamento", "Outro"]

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

        lbl = QLabel("📋 GESTÃO DE ORÇAMENTOS & PEDIDOS (B2B)")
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

        btn_home = QPushButton("🏠 Voltar para Home")
        btn_home.setStyleSheet("background-color: #34495e; color: white; padding: 8px; font-weight: bold;")
        btn_home.clicked.connect(self.go_home)
        h_layout.addWidget(btn_home)
        layout.addWidget(header)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels(["Número", "Cliente", "Data", "Valor Total", "Status", "Item", "OS", "Financeiro"])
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
                os_number TEXT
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
                   item_type, item_description, vehicle_info, phone_info, photo_path, os_number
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
            self.table.setItem(r, 5, QTableWidgetItem(str(data[5] or "")))

            status_combo = QComboBox()
            status_combo.addItems(self.ORDER_STATUS_OPTIONS)
            if data[4] in self.ORDER_STATUS_OPTIONS:
                status_combo.setCurrentText(data[4])
            status_combo.currentTextChanged.connect(lambda status, row=r: self.on_status_changed(row, status))
            self.table.setCellWidget(r, 4, status_combo)

            os_btn = QPushButton(str(data[10] or "Gerar OS"))
            os_btn.clicked.connect(lambda _, row=r: self.generate_os_for_order(row))
            self.table.setCellWidget(r, 6, os_btn)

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
            self.table.setCellWidget(r, 7, btn_invoice)

            self.table.item(r, 0).setData(
                Qt.UserRole,
                {
                    "item_description": data[6] or "",
                    "vehicle_info": data[7] or "",
                    "phone_info": data[8] or "",
                    "photo_path": data[9] or "",
                    "os_number": data[10] or "",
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
        info = (
            f"Descrição: {meta.get('item_description','-')}\n"
            f"Veículo: {meta.get('vehicle_info','-')}\n"
            f"Celular: {meta.get('phone_info','-')}\n"
            f"OS vinculada: {meta.get('os_number','-') or '-'}"
        )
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
            item_tipo = self.table.item(row_index, 5).text() if self.table.item(row_index, 5) else "Item"
            meta = self.table.item(row_index, 0).data(Qt.UserRole) or {}
            item_desc = (meta.get("item_description") or "").strip()
            photo_path = (meta.get("photo_path") or "").strip()
            empresa = {"razao_social": "FTHEC ERP", "cnpj": "00.000.000/0001-00", "telefone": "(16) 9999-9999"}
            itens = [{
                "nome": item_tipo or "Item/Serviço",
                "qtd": 1,
                "preco": float(valor_total.replace("R$ ", "").replace(".", "").replace(",", ".")),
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

    def new_order(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Novo Orçamento / Pedido")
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

        form.addRow("Número:", ed_number)
        form.addRow("Cliente:", ed_customer)
        form.addRow("Data:", ed_date)
        form.addRow("Valor total (R$):", ed_total)
        form.addRow("Status:", cb_status)
        form.addRow("Tipo do item:", cb_item_type)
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
        item_desc = ed_item_desc.text().strip()
        vehicle_info = ed_vehicle.text().strip()
        phone_info = ed_phone.text().strip()
        photo_path = ed_photo.text().strip()

        if not order_number or not customer or not order_date or not total_txt:
            QMessageBox.warning(self, "Pedidos", "Preencha número, cliente, data e valor total.")
            return

        try:
            total_val = float(total_txt.replace(".", "").replace(",", "."))
        except Exception:
            QMessageBox.warning(self, "Pedidos", "Valor total inválido.")
            return

        total_value = f"R$ {total_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        try:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO orders (
                    order_number, customer_name, order_date, total_value, status,
                    item_type, item_description, vehicle_info, phone_info, photo_path, os_number
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (order_number, customer, order_date, total_value, status, item_type, item_desc, vehicle_info, phone_info, photo_path, ""),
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
