from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, 
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame, 
    QComboBox, QLineEdit, QGroupBox, QPlainTextEdit, QMessageBox, QInputDialog, QAbstractItemView
)
from PySide6.QtCore import Qt
# Mantendo sua importação de PDF caso queira usar depois
from app.utils.pdf_generator import gerar_pdf_os
import os
import sqlite3
from app.core.config import settings

class OSPage(QWidget):
    def __init__(self, bus=None, go_home_callback=None):
        super().__init__()
        self.bus = bus
        self.go_home_callback = go_home_callback
        self._db_path = settings.db_file_path
        self.init_ui()
    
    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(15)

        # --- CABEÇALHO ---
        header_lay = QHBoxLayout()
        title = QLabel("Gestão de Ordens de Serviço")
        title.setStyleSheet("font-size: 22px; font-weight: bold; color: #2c3e50;")
        
        btn_new_os = QPushButton("+ Nova OS")
        btn_new_os.setStyleSheet("background-color: #3498db; color: white; font-weight: bold; padding: 10px 20px; border-radius: 5px;")
        btn_new_os.clicked.connect(self.handle_new_os) # Conectado
        btn_home = QPushButton("🏠 Voltar para Home")
        btn_home.setStyleSheet("background-color: #34495e; color: white; font-weight: bold; padding: 10px 20px; border-radius: 5px;")
        btn_home.clicked.connect(self.go_home)
        
        header_lay.addWidget(title)
        header_lay.addStretch()
        header_lay.addWidget(btn_new_os)
        header_lay.addWidget(btn_home)
        layout.addLayout(header_lay)

        # --- GRID DE ORDENS ---
        self.table_os = QTableWidget(0, 5) # 5 Colunas
        self.table_os.setHorizontalHeaderLabels([
            "Nº OS", "Cliente", "Equipamento/Veículo", "Status", "Total (R$)"
        ])
        self.table_os.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_os.setSelectionBehavior(QAbstractItemView.SelectRows) # Seleciona linha inteira
        self.table_os.setStyleSheet("background-color: white; border-radius: 5px;")
        # Ao clicar na tabela, preenche os detalhes abaixo
        self.table_os.itemSelectionChanged.connect(self.populate_details)
        layout.addWidget(self.table_os)

        # --- FORMULÁRIO DE DETALHES ---
        detail_box = QGroupBox("Detalhes da OS Selecionada")
        detail_lay = QVBoxLayout(detail_box)
        
        self.txt_problem = QPlainTextEdit()
        self.txt_problem.setPlaceholderText("Descrição do defeito reclamado pelo cliente...")
        self.txt_problem.setMaximumHeight(80)
        
        status_lay = QHBoxLayout()
        status_lay.addWidget(QLabel("Mudar Status:"))
        self.combo_status = QComboBox()
        self.combo_status.addItems(["Aguardando Início", "Em Manutenção", "Aguardando Peças", "Finalizada", "Entregue"])
        
        btn_print = QPushButton("🖨️ Imprimir OS")
        btn_print.clicked.connect(self.handle_imprimir_os)
        
        status_lay.addWidget(self.combo_status)
        status_lay.addStretch()
        status_lay.addWidget(btn_print)
        
        detail_lay.addWidget(self.txt_problem)
        detail_lay.addLayout(status_lay)
        layout.addWidget(detail_box)

        self._load_linked_orders_as_os()

    def _connect(self):
        return sqlite3.connect(self._db_path)

    def _load_linked_orders_as_os(self):
        self.table_os.setRowCount(0)
        try:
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
            rows = conn.execute(
                """
                SELECT os_number, customer_name, item_type, item_description, status, total_value, photo_path, vehicle_info, phone_info
                FROM orders
                WHERE os_number IS NOT NULL AND TRIM(os_number) <> ''
                ORDER BY id DESC
                """
            ).fetchall()
            conn.close()

            if not rows:
                self.add_os_row("001/2026", "Sem vínculo", "Item não informado", "Aguardando Início", "R$ 0,00", "Nenhuma OS vinda de pedidos ainda.")
                return

            status_map = {
                "Aguardando pagamento": "Aguardando Início",
                "Em separação": "Em Manutenção",
                "Em transporte": "Aguardando Peças",
                "Entregue ao cliente": "Entregue",
            }
            for os_number, customer, item_type, item_desc, order_status, total_value, photo_path, vehicle_info, phone_info in rows:
                desc = item_desc or "Sem descrição"
                os_status = status_map.get(order_status, "Aguardando Início")
                equip = f"{item_type or 'Item'}"
                self.add_os_row(
                    str(os_number),
                    str(customer),
                    equip,
                    os_status,
                    str(total_value),
                    desc,
                    str(photo_path or ""),
                    str(vehicle_info or ""),
                    str(phone_info or ""),
                )
        except Exception:
            # fallback visual para não quebrar a tela
            self.add_os_row("001/2026", "Sem vínculo", "Item não informado", "Aguardando Início", "R$ 0,00", "Falha ao carregar vínculos com pedidos.")

    def add_os_row(self, num, cliente, equip, status, total, desc="", photo_path="", vehicle_info="", phone_info=""):
        row = self.table_os.rowCount()
        self.table_os.insertRow(row)
        self.table_os.setItem(row, 0, QTableWidgetItem(num))
        self.table_os.setItem(row, 1, QTableWidgetItem(cliente))
        self.table_os.setItem(row, 2, QTableWidgetItem(equip))
        self.table_os.setItem(row, 3, QTableWidgetItem(status))
        self.table_os.setItem(row, 4, QTableWidgetItem(total))
        # Guardamos metadados escondidos no item 0 para recuperar depois
        self.table_os.item(row, 0).setData(
            Qt.UserRole,
            {
                "descricao": desc,
                "photo_path": photo_path,
                "vehicle_info": vehicle_info,
                "phone_info": phone_info,
            },
        )

    def handle_new_os(self):
        # Criação rápida via Dialogs
        cliente, ok1 = QInputDialog.getText(self, "Nova OS", "Nome do Cliente:")
        if ok1 and cliente:
            equip, ok2 = QInputDialog.getText(self, "Nova OS", "Equipamento/Veículo:")
            if ok2 and equip:
                num = f"{self.table_os.rowCount() + 1:03d}/2026"
                self.add_os_row(num, cliente, equip, "Aguardando Início", "R$ 0,00", "Defeito a avaliar")
                QMessageBox.information(self, "Sucesso", f"OS {num} aberta com sucesso!")

    def go_home(self):
        if callable(self.go_home_callback):
            self.go_home_callback()

    def populate_details(self):
        """Preenche o formulário de baixo quando clica na tabela"""
        rows = self.table_os.selectionModel().selectedRows()
        if rows:
            row = rows[0].row()
            status = self.table_os.item(row, 3).text()
            meta = self.table_os.item(row, 0).data(Qt.UserRole) or {}
            desc = meta.get("descricao", "")
            
            self.txt_problem.setPlainText(desc)
            index = self.combo_status.findText(status)
            if index >= 0:
                self.combo_status.setCurrentIndex(index)

    def handle_imprimir_os(self):
        rows = self.table_os.selectionModel().selectedRows()
        if not rows:
            QMessageBox.warning(self, "Aviso", "Selecione uma OS na tabela para imprimir.")
            return
            
        row = rows[0].row()
        # Coleta dados da linha selecionada
        meta = self.table_os.item(row, 0).data(Qt.UserRole) or {}
        dados = {
            "numero": self.table_os.item(row, 0).text(),
            "cliente": self.table_os.item(row, 1).text(),
            "equipamento": self.table_os.item(row, 2).text(),
            "status": self.table_os.item(row, 3).text(),
            "total": self.table_os.item(row, 4).text(),
            "descricao": self.txt_problem.toPlainText(),
            "photo_path": meta.get("photo_path", ""),
            "vehicle_info": meta.get("vehicle_info", ""),
            "phone_info": meta.get("phone_info", ""),
        }

        try:
            arquivo = gerar_pdf_os(dados)
            os.startfile(arquivo) 
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Erro ao gerar PDF: {e}\n(Verifique se instalou 'reportlab')")
