from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QTabWidget, QMessageBox
)
from PySide6.QtCore import Qt

from app.clients.api_client import ApiClient
class FinancePage(QWidget):
    """Tela ajustada para Entrada de Produto + Gestão de Estoque + Giro de Vendas."""

    def __init__(self, api_base_url: str, bus=None):
        super().__init__()
        self.bus = bus
        self.client = ApiClient(api_base_url)
        self.init_ui()
        self.connect_events()
        self.refresh_all()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        header_row = QHBoxLayout()
        title = QLabel("ESTOQUE OPERACIONAL - ENTRADA E GIRO DE PRODUTOS")
        title.setStyleSheet("font-size: 20px; font-weight: bold; color: #22c55e;")
        header_row.addWidget(title)
        header_row.addStretch()
        self.btn_refresh = QPushButton("Atualizar")
        self.btn_refresh.clicked.connect(self.refresh_all)
        header_row.addWidget(self.btn_refresh)
        layout.addLayout(header_row)

        kpi_row = QHBoxLayout()
        self.card_total_products = self.create_card("Produtos Cadastrados", "0", "#3b82f6")
        self.card_total_stock = self.create_card("Itens em Estoque", "0", "#22c55e")
        self.card_low_stock = self.create_card("Produtos em Alerta", "0", "#ef4444")
        kpi_row.addWidget(self.card_total_products, 1)
        kpi_row.addWidget(self.card_total_stock, 1)
        kpi_row.addWidget(self.card_low_stock, 1)
        layout.addLayout(kpi_row)

        tools = QHBoxLayout()
        self.btn_open_entry = QPushButton("Ir para Entrada de Produto")
        self.btn_open_entry.clicked.connect(self.open_entry_page)
        tools.addWidget(self.btn_open_entry)
        tools.addStretch()
        layout.addLayout(tools)

        self.tabs = QTabWidget()
        self.tab_rotation = QWidget()
        self.setup_rotation_tab()
        self.tabs.addTab(self.tab_rotation, "📈 Dashboard de Giro")
        layout.addWidget(self.tabs)

    def connect_events(self):
        if not self.bus:
            return
        if hasattr(self.bus, "stock_changed"):
            self.bus.stock_changed.connect(self.refresh_all)
        if hasattr(self.bus, "products_changed"):
            self.bus.products_changed.connect(self.refresh_all)

    def create_card(self, title, value, color):
        card = QFrame()
        card.setMinimumHeight(96)
        card.setStyleSheet(
            f"background-color: #ffffff; border-radius: 8px; border-left: 5px solid {color};"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("color: #6b7280; font-size: 12px; font-weight: bold;")
        lbl_value = QLabel(value)
        lbl_value.setObjectName("CardValue")
        lbl_value.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: 900;")
        lay.addWidget(lbl_title)
        lay.addWidget(lbl_value)
        return card

    def setup_rotation_tab(self):
        lay = QVBoxLayout(self.tab_rotation)
        lay.setSpacing(10)

        lbl_info = QLabel("Análise dos últimos 30 dias")
        lbl_info.setStyleSheet("color: #6b7280; font-weight: bold;")
        lay.addWidget(lbl_info)

        row = QHBoxLayout()

        left_box = QVBoxLayout()
        left_box.addWidget(QLabel("🔥 Produtos em Alta de Vendas"))
        self.table_top_sellers = QTableWidget(0, 4)
        self.table_top_sellers.setHorizontalHeaderLabels(["Produto", "SKU", "Qtd Vendida", "Estoque"])
        self.table_top_sellers.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_top_sellers.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_top_sellers.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_top_sellers.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        left_box.addWidget(self.table_top_sellers)

        right_box = QVBoxLayout()
        right_box.addWidget(QLabel("🧊 Produtos Sem Saída"))
        self.table_no_movement = QTableWidget(0, 4)
        self.table_no_movement.setHorizontalHeaderLabels(["Produto", "SKU", "Estoque", "Mínimo"])
        self.table_no_movement.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_no_movement.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table_no_movement.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_no_movement.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        right_box.addWidget(self.table_no_movement)

        row.addLayout(left_box, 1)
        row.addLayout(right_box, 1)
        lay.addLayout(row)

    def open_entry_page(self):
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("open_inventory_page")

    def refresh_all(self):
        try:
            self.btn_refresh.setEnabled(False)
            self.refresh_stock()
            self.refresh_rotation()
        except Exception as e:
            QMessageBox.warning(self, "Aviso", f"Falha ao atualizar dados: {e}")
        finally:
            self.btn_refresh.setEnabled(True)

    def refresh_stock(self):
        products = self.client.list_products()
        total_products = len(products)
        total_stock = sum(int(p.get("stock_qty", 0) or 0) for p in products)
        low_stock = sum(
            1 for p in products
            if int(p.get("stock_qty", 0) or 0) <= int(p.get("min_stock", 5) or 5)
        )

        self.card_total_products.findChild(QLabel, "CardValue").setText(str(total_products))
        self.card_total_stock.findChild(QLabel, "CardValue").setText(str(total_stock))
        self.card_low_stock.findChild(QLabel, "CardValue").setText(str(low_stock))

    def refresh_rotation(self):
        data = self.client.reports_sales_rotation(days=30)
        top_sellers = data.get("top_sellers", [])
        no_movement = data.get("no_movement", [])

        self.table_top_sellers.setRowCount(0)
        for item in top_sellers:
            r = self.table_top_sellers.rowCount()
            self.table_top_sellers.insertRow(r)
            self.table_top_sellers.setItem(r, 0, QTableWidgetItem(item.get("name", "-")))
            self.table_top_sellers.setItem(r, 1, QTableWidgetItem(item.get("sku", "-") or "-"))
            self.table_top_sellers.setItem(r, 2, QTableWidgetItem(str(int(item.get("qty_sold", 0)))))
            self.table_top_sellers.setItem(r, 3, QTableWidgetItem(str(int(item.get("stock_qty", 0)))))

        self.table_no_movement.setRowCount(0)
        for item in no_movement:
            r = self.table_no_movement.rowCount()
            self.table_no_movement.insertRow(r)
            self.table_no_movement.setItem(r, 0, QTableWidgetItem(item.get("name", "-")))
            self.table_no_movement.setItem(r, 1, QTableWidgetItem(item.get("sku", "-") or "-"))
            self.table_no_movement.setItem(r, 2, QTableWidgetItem(str(int(item.get("stock_qty", 0)))))
            self.table_no_movement.setItem(r, 3, QTableWidgetItem(str(int(item.get("min_stock", 0)))))
