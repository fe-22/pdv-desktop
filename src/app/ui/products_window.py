from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QFrame,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QMessageBox,
    QAbstractItemView,
    QDialog,
    QHeaderView,
    QLineEdit,
    QFormLayout,
    QDoubleSpinBox,
    QSpinBox,
)
from PySide6.QtCore import Qt
import httpx
import sqlite3
from datetime import datetime

from app.clients.api_client import ApiClient
from app.core.config import settings
from app.ui.product_dialog import ProductDialog
from app.ui.stock_dialog import StockDialog


class ReferenceManagerPage(QWidget):
    """CRUD simples para cadastros auxiliares do módulo de produtos."""

    def __init__(self, kind: str, title: str, hint: str):
        super().__init__()
        self.kind = kind
        self._selected_id: int | None = None
        self._ensure_table()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QLabel(title)
        header.setStyleSheet("font-size: 18px; font-weight: 800; color: #111827;")
        layout.addWidget(header)

        subtitle = QLabel(hint)
        subtitle.setStyleSheet("color: #4b5563;")
        layout.addWidget(subtitle)

        form = QFormLayout()
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("Nome")
        self.ed_description = QLineEdit()
        self.ed_description.setPlaceholderText("Descrição opcional")
        form.addRow("Nome:", self.ed_name)
        form.addRow("Descrição:", self.ed_description)
        layout.addLayout(form)

        actions = QHBoxLayout()
        btn_new = QPushButton("Novo")
        btn_save = QPushButton("Salvar")
        btn_delete = QPushButton("Excluir")
        btn_refresh = QPushButton("Atualizar")
        btn_new.clicked.connect(self.clear_form)
        btn_save.clicked.connect(self.save)
        btn_delete.clicked.connect(self.delete_selected)
        btn_refresh.clicked.connect(self.load)
        actions.addWidget(btn_new)
        actions.addWidget(btn_save)
        actions.addWidget(btn_delete)
        actions.addStretch(1)
        actions.addWidget(btn_refresh)
        layout.addLayout(actions)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["ID", "Nome", "Descrição"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.table, 1)

        self.load()

    def _connect(self):
        return sqlite3.connect(settings.db_file_path)

    def _ensure_table(self):
        conn = self._connect()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS product_reference_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_product_reference_kind_name
            ON product_reference_data(kind, name)
            """
        )
        conn.commit()
        conn.close()

    def load(self):
        conn = self._connect()
        rows = conn.execute(
            """
            SELECT id, name, COALESCE(description, '')
              FROM product_reference_data
             WHERE kind = ?
             ORDER BY name COLLATE NOCASE
            """,
            (self.kind,),
        ).fetchall()
        conn.close()

        self.table.setRowCount(0)
        for row_data in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            for col, value in enumerate(row_data):
                self.table.setItem(row, col, QTableWidgetItem(str(value or "")))
        self.table.resizeRowsToContents()

    def clear_form(self):
        self._selected_id = None
        self.table.clearSelection()
        self.ed_name.clear()
        self.ed_description.clear()
        self.ed_name.setFocus()

    def _on_selection_changed(self):
        row = self.table.currentRow()
        if row < 0:
            return
        self._selected_id = int(self.table.item(row, 0).text())
        self.ed_name.setText(self.table.item(row, 1).text())
        self.ed_description.setText(self.table.item(row, 2).text())

    def save(self):
        name = self.ed_name.text().strip()
        description = self.ed_description.text().strip() or None
        if not name:
            QMessageBox.warning(self, "Cadastro", "Informe o nome.")
            return

        now = datetime.now().isoformat()
        conn = self._connect()
        try:
            if self._selected_id is None:
                conn.execute(
                    """
                    INSERT INTO product_reference_data (kind, name, description, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (self.kind, name, description, now),
                )
            else:
                conn.execute(
                    """
                    UPDATE product_reference_data
                       SET name = ?, description = ?, updated_at = ?
                     WHERE id = ? AND kind = ?
                    """,
                    (name, description, now, self._selected_id, self.kind),
                )
            conn.commit()
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "Cadastro", "Já existe um registro com este nome.")
            return
        finally:
            conn.close()

        self.clear_form()
        self.load()

    def delete_selected(self):
        if self._selected_id is None:
            QMessageBox.warning(self, "Cadastro", "Selecione um registro.")
            return
        if QMessageBox.question(self, "Excluir", "Confirmar exclusão?") != QMessageBox.Yes:
            return

        conn = self._connect()
        conn.execute(
            "DELETE FROM product_reference_data WHERE id = ? AND kind = ?",
            (self._selected_id, self.kind),
        )
        conn.commit()
        conn.close()
        self.clear_form()
        self.load()


class PriceDialog(QDialog):
    def __init__(self, parent=None, *, product_name: str, price: float, cost_price: float, min_stock: int):
        super().__init__(parent)
        self.setWindowTitle(f"Preços - {product_name}")
        layout = QFormLayout(self)

        self.sp_cost = QDoubleSpinBox()
        self.sp_cost.setRange(0.0, 1_000_000.0)
        self.sp_cost.setDecimals(2)
        self.sp_cost.setValue(float(cost_price or 0.0))

        self.sp_price = QDoubleSpinBox()
        self.sp_price.setRange(0.0, 1_000_000.0)
        self.sp_price.setDecimals(2)
        self.sp_price.setValue(float(price or 0.0))

        self.sp_min_stock = QSpinBox()
        self.sp_min_stock.setRange(0, 1_000_000)
        self.sp_min_stock.setValue(int(min_stock or 0))

        layout.addRow("Preço de custo:", self.sp_cost)
        layout.addRow("Preço de venda:", self.sp_price)
        layout.addRow("Estoque mínimo:", self.sp_min_stock)

        buttons = QHBoxLayout()
        btn_cancel = QPushButton("Cancelar")
        btn_save = QPushButton("Salvar")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_save)
        layout.addRow(buttons)

    def values(self) -> tuple[float, float, int]:
        return float(self.sp_price.value()), float(self.sp_cost.value()), int(self.sp_min_stock.value())


class ProductsWindow(QWidget):
    def __init__(self, api_base_url: str, bus=None, go_home_callback=None):
        super().__init__()

        self.client = ApiClient(api_base_url)
        self.bus = bus
        self.go_home_callback = go_home_callback
        self._products_by_id: dict[int, dict] = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        self.sidebar = self._build_sidebar()
        root.addWidget(self.sidebar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(8)

        self.stack = QStackedWidget()
        self.page_products = QWidget()
        self.page_products_layout = QVBoxLayout(self.page_products)
        self.page_products_layout.setContentsMargins(0, 0, 0, 0)
        self.page_products_layout.setSpacing(8)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["ID", "Nome", "SKU", "Estoque"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                color: #111827;
                gridline-color: #e5e7eb;
                alternate-background-color: #f9fafb;
                border: 1px solid #d1d5db;
                border-radius: 8px;
            }
            QTableWidget::item {
                color: #111827;
                padding: 6px 8px;
            }
            QTableWidget::item:selected {
                background: #dbeafe;
                color: #0f172a;
            }
            QHeaderView::section {
                background-color: #f3f4f6;
                color: #111827;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid #d1d5db;
                padding: 6px 8px;
            }
        """)

        actions = QHBoxLayout()

        btn_stock = QPushButton("Entrada de estoque")
        btn_stock.clicked.connect(self.adjust_stock)

        btn_buy = QPushButton("Compra / Entrada")
        btn_buy.clicked.connect(self.adjust_stock)

        btn_labels = QPushButton("Imprimir etiqueta")
        btn_labels.clicked.connect(self.print_selected_product_label)

        btn_new = QPushButton("Novo")
        btn_new.clicked.connect(self.create_new)

        btn_edit = QPushButton("Editar")
        btn_edit.clicked.connect(self.edit_selected)

        btn_delete = QPushButton("Excluir")
        btn_delete.clicked.connect(self.delete_selected)

        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_products)

        actions.addWidget(btn_stock)
        actions.addWidget(btn_buy)
        actions.addWidget(btn_labels)
        actions.addWidget(btn_new)
        actions.addWidget(btn_edit)
        actions.addWidget(btn_delete)
        actions.addStretch(1)
        actions.addWidget(btn_refresh)

        self.page_products_layout.addLayout(actions)
        self.page_products_layout.addWidget(self.table)
        self.stack.addWidget(self.page_products)

        self.reference_pages = {
            0: ReferenceManagerPage(
                "category",
                "Categorias",
                "Cadastre grupos para organizar produtos por tipo ou família.",
            ),
            1: ReferenceManagerPage(
                "brand",
                "Marcas",
                "Cadastre marcas e fabricantes usados no catálogo.",
            ),
            2: ReferenceManagerPage(
                "collection",
                "Coleções",
                "Cadastre coleções, campanhas ou linhas sazonais.",
            ),
            3: ReferenceManagerPage(
                "attribute",
                "Atributos",
                "Cadastre atributos como material, linha, gênero ou acabamento.",
            ),
            4: ReferenceManagerPage(
                "unit",
                "Unidade de Medida",
                "Cadastre unidades como UN, CX, KG, M ou PAR.",
            ),
        }
        for page in self.reference_pages.values():
            self.stack.addWidget(page)

        self.page_purchase = self._build_purchase_page()
        self.page_prices = self._build_prices_page()
        self.stack.addWidget(self.page_purchase)
        self.stack.addWidget(self.page_prices)

        content_layout.addWidget(self.stack)
        root.addWidget(content, 1)

        self.load_products()
        self.menu.setCurrentRow(6)  # Estoque
        self._on_menu_changed(6)

    def _build_sidebar(self):
        frame = QFrame()
        frame.setFixedWidth(240)
        frame.setStyleSheet("QFrame { background: #f3f4f6; border-radius: 12px; }")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        title = QLabel("Produtos")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #5b21b6; padding: 10px 8px; background: #ddd6fe; border-radius: 10px;")
        lay.addWidget(title)

        btn_home = QPushButton("Home")
        btn_home.setStyleSheet(
            "QPushButton { background:#111827; color:#f8fafc; border:none; border-radius:8px; padding:10px; font-weight:700; }"
            "QPushButton:hover { background:#374151; }"
        )
        btn_home.clicked.connect(self._go_home)
        lay.addWidget(btn_home)

        self.menu = QListWidget()
        self.menu.setStyleSheet("""
            QListWidget { background: transparent; border: none; color: #111827; }
            QListWidget::item { padding: 10px 8px; color: #111827; border-radius: 8px; }
            QListWidget::item:selected { background: #ede9fe; color: #5b21b6; font-weight: 700; }
        """)
        items = [
            "Categorias",
            "Marcas",
            "Coleções",
            "Atributos",
            "Unidade de Medida",
            "Compra",
            "Estoque",
            "Preços",
        ]
        for text in items:
            self.menu.addItem(QListWidgetItem(text))
        self.menu.currentRowChanged.connect(self._on_menu_changed)
        lay.addWidget(self.menu, 1)
        return frame

    def _go_home(self):
        if self.go_home_callback:
            self.go_home_callback()
        else:
            self.hide()

    def print_selected_product_label(self):
        product = self._selected_product()
        if not product:
            QMessageBox.warning(self, "Etiqueta", "Selecione um produto para imprimir a etiqueta.")
            return
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("print_product_label", product.get("id"))
            return
        QMessageBox.warning(self, "Etiqueta", "Não foi possível abrir a impressão de etiqueta.")

    def _on_menu_changed(self, row: int):
        if row in self.reference_pages:
            self.reference_pages[row].load()
            self.stack.setCurrentWidget(self.reference_pages[row])
        elif row == 5:
            self.load_products()
            self.stack.setCurrentWidget(self.page_purchase)
        elif row == 6:
            self.load_products()
            self.stack.setCurrentWidget(self.page_products)
        elif row == 7:
            self.load_products()
            self.stack.setCurrentWidget(self.page_prices)

    def _build_purchase_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Compra / Entrada")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #111827;")
        layout.addWidget(title)

        subtitle = QLabel("Selecione um produto e registre entrada de estoque com motivo de compra ou ajuste.")
        subtitle.setStyleSheet("color: #4b5563;")
        layout.addWidget(subtitle)

        actions = QHBoxLayout()
        btn_entry = QPushButton("Registrar entrada")
        btn_new = QPushButton("Novo produto")
        btn_refresh = QPushButton("Atualizar")
        btn_entry.clicked.connect(self.adjust_stock_from_purchase)
        btn_new.clicked.connect(self.create_new)
        btn_refresh.clicked.connect(self.load_products)
        actions.addWidget(btn_entry)
        actions.addWidget(btn_new)
        actions.addStretch(1)
        actions.addWidget(btn_refresh)
        layout.addLayout(actions)

        self.table_purchase = QTableWidget(0, 5)
        self.table_purchase.setHorizontalHeaderLabels(["ID", "Nome", "SKU", "Estoque", "Custo"])
        self._setup_product_table(self.table_purchase)
        layout.addWidget(self.table_purchase, 1)
        return page

    def _build_prices_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Preços")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #111827;")
        layout.addWidget(title)

        subtitle = QLabel("Edite preço de custo, preço de venda e estoque mínimo.")
        subtitle.setStyleSheet("color: #4b5563;")
        layout.addWidget(subtitle)

        actions = QHBoxLayout()
        btn_edit = QPushButton("Editar preço")
        btn_refresh = QPushButton("Atualizar")
        btn_edit.clicked.connect(self.edit_price_selected)
        btn_refresh.clicked.connect(self.load_products)
        actions.addWidget(btn_edit)
        actions.addStretch(1)
        actions.addWidget(btn_refresh)
        layout.addLayout(actions)

        self.table_prices = QTableWidget(0, 6)
        self.table_prices.setHorizontalHeaderLabels(["ID", "Nome", "SKU", "Custo", "Venda", "Margem"])
        self._setup_product_table(self.table_prices)
        layout.addWidget(self.table_prices, 1)
        return page

    def _setup_product_table(self, table: QTableWidget):
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col in range(2, table.columnCount()):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)

    def _selected_product_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        return int(self.table.item(row, 0).text())

    def _selected_product(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0:
            return None

        product_id = int(self.table.item(row, 0).text())
        name = self.table.item(row, 1).text()
        sku = self.table.item(row, 2).text() or None

        stock_txt = self.table.item(row, 3).text() if self.table.columnCount() > 3 else "0"
        try:
            stock_qty = int(stock_txt)
        except Exception:
            stock_qty = 0

        return {
            "id": product_id,
            "name": name,
            "sku": sku,
            "stock_qty": stock_qty,
        }

    def _row_data(self, row: int) -> dict:
        product_id = int(self.table.item(row, 0).text())
        cached = self._products_by_id.get(product_id, {})
        return {
            "id": product_id,
            "name": cached.get("name", self.table.item(row, 1).text()),
            "sku": cached.get("sku", self.table.item(row, 2).text() or None),
            "price": float(cached.get("price", 0.0) or 0.0),
            "cost_price": float(cached.get("cost_price", 0.0) or 0.0),
            "stock_qty": int(cached.get("stock_qty", 0) or 0),
            "min_stock": int(cached.get("min_stock", 0) or 0),
            "grade": cached.get("grade"),
            "color": cached.get("color"),
            "barcode": cached.get("barcode"),
            "has_grade": bool(cached.get("has_grade") or False),
            "size_qty_map": cached.get("size_qty_map"),
            "color_qty_map": cached.get("color_qty_map"),
            "photo_path": cached.get("photo_path"),
        }

    def load_products(self):
        try:
            products = self.client.list_products()
            self._products_by_id = {
                int(p.get("id")): p for p in products if p.get("id") is not None
            }
            self.table.setRowCount(0)

            for p in products:
                row = self.table.rowCount()
                self.table.insertRow(row)
                self.table.setItem(row, 0, QTableWidgetItem(str(p["id"])))
                self.table.setItem(row, 1, QTableWidgetItem(p["name"]))
                self.table.setItem(row, 2, QTableWidgetItem(p.get("sku") or ""))
                stock_item = QTableWidgetItem(str(p.get("stock_qty", 0)))
                stock_item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, 3, stock_item)

            self.table.resizeRowsToContents()
            self._load_purchase_table(products)
            self._load_prices_table(products)
        except Exception as e:
            QMessageBox.critical(self, "Erro", str(e))

    def _load_purchase_table(self, products: list[dict]):
        if not hasattr(self, "table_purchase"):
            return
        self.table_purchase.setRowCount(0)
        for p in products:
            row = self.table_purchase.rowCount()
            self.table_purchase.insertRow(row)
            self.table_purchase.setItem(row, 0, QTableWidgetItem(str(p.get("id"))))
            self.table_purchase.setItem(row, 1, QTableWidgetItem(str(p.get("name") or "")))
            self.table_purchase.setItem(row, 2, QTableWidgetItem(str(p.get("sku") or "")))
            self.table_purchase.setItem(row, 3, QTableWidgetItem(str(p.get("stock_qty", 0))))
            self.table_purchase.setItem(row, 4, QTableWidgetItem(f"R$ {float(p.get('cost_price', 0.0) or 0.0):,.2f}"))
        self.table_purchase.resizeRowsToContents()

    def _load_prices_table(self, products: list[dict]):
        if not hasattr(self, "table_prices"):
            return
        self.table_prices.setRowCount(0)
        for p in products:
            cost = float(p.get("cost_price", 0.0) or 0.0)
            price = float(p.get("price", 0.0) or 0.0)
            margin = ((price - cost) / price * 100.0) if price > 0 else 0.0
            row = self.table_prices.rowCount()
            self.table_prices.insertRow(row)
            self.table_prices.setItem(row, 0, QTableWidgetItem(str(p.get("id"))))
            self.table_prices.setItem(row, 1, QTableWidgetItem(str(p.get("name") or "")))
            self.table_prices.setItem(row, 2, QTableWidgetItem(str(p.get("sku") or "")))
            self.table_prices.setItem(row, 3, QTableWidgetItem(f"R$ {cost:,.2f}"))
            self.table_prices.setItem(row, 4, QTableWidgetItem(f"R$ {price:,.2f}"))
            self.table_prices.setItem(row, 5, QTableWidgetItem(f"{margin:.1f}%"))
        self.table_prices.resizeRowsToContents()

    def _friendly_error(self, err: Exception) -> str:
        if isinstance(err, httpx.HTTPStatusError):
            try:
                payload = err.response.json()
                detail = payload.get("detail")
                if detail:
                    return str(detail)
            except Exception:
                pass
        return str(err)

    def _selected_product_from_table(self, table: QTableWidget) -> dict | None:
        row = table.currentRow()
        if row < 0:
            return None
        product_id = int(table.item(row, 0).text())
        cached = self._products_by_id.get(product_id)
        if cached:
            return {
                "id": product_id,
                "name": cached.get("name") or table.item(row, 1).text(),
                "sku": cached.get("sku"),
                "stock_qty": int(cached.get("stock_qty", 0) or 0),
            }
        return {
            "id": product_id,
            "name": table.item(row, 1).text(),
            "sku": table.item(row, 2).text() if table.columnCount() > 2 else None,
            "stock_qty": 0,
        }

    def _product_update_payload(self, product: dict, **overrides) -> dict:
        payload = {
            "name": product.get("name") or "",
            "sku": product.get("sku") or None,
            "price": float(product.get("price", 0.0) or 0.0),
            "cost_price": float(product.get("cost_price", 0.0) or 0.0),
            "stock_qty": int(product.get("stock_qty", 0) or 0),
            "min_stock": int(product.get("min_stock", 0) or 0),
            "type": product.get("type") or "product",
            "ncm_code": product.get("ncm_code"),
            "ipi_rate": float(product.get("ipi_rate", 0.0) or 0.0),
            "icms_rate": float(product.get("icms_rate", 0.0) or 0.0),
            "photo_path": product.get("photo_path"),
            "grade": product.get("grade"),
            "color": product.get("color"),
            "has_grade": bool(product.get("has_grade") or False),
            "size_qty_map": product.get("size_qty_map"),
            "color_qty_map": product.get("color_qty_map"),
            "barcode": product.get("barcode"),
        }
        payload.update(overrides)
        return payload

    def create_new(self):
        dlg = ProductDialog(self, title="Novo produto")
        if dlg.exec() != QDialog.Accepted:
            return

        payload = dlg.values()
        if not payload["name"]:
            QMessageBox.warning(self, "Atenção", "Informe o nome do produto.")
            return

        try:
            self.client.create_product(**payload)
            self.load_products()

            if self.bus:
                self.bus.products_changed.emit()

        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def edit_selected(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return

        data = self._row_data(row)
        dlg = ProductDialog(
            self,
            title=f"Editar produto #{data['id']}",
            name=data["name"],
            sku=data["sku"] or "",
            price=data["price"],
            cost_price=data["cost_price"],
            stock_qty=data["stock_qty"],
            min_stock=data["min_stock"],
            grade=data.get("grade") or "",
            color=data.get("color") or "",
            barcode=data.get("barcode") or "",
            has_grade=bool(data.get("has_grade") or False),
            size_qty_map=data.get("size_qty_map") or "",
            color_qty_map=data.get("color_qty_map") or "",
            photo_path=data.get("photo_path") or "",
        )

        if dlg.exec() != QDialog.Accepted:
            return

        payload = dlg.values()

        try:
            self.client.update_product(product_id=data["id"], **payload)
            self.load_products()

            if self.bus:
                self.bus.products_changed.emit()

        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def delete_selected(self):
        product_id = self._selected_product_id()
        if product_id is None:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return

        if QMessageBox.question(self, "Confirmar", f"Excluir produto {product_id}?") != QMessageBox.Yes:
            return

        try:
            self.client.delete_product(product_id)
            self.load_products()

            if self.bus:
                self.bus.products_changed.emit()

        except Exception as e:
            QMessageBox.critical(self, "Erro", str(e))

    def adjust_stock_from_purchase(self):
        data = self._selected_product_from_table(self.table_purchase)
        self.adjust_stock(data)

    def edit_price_selected(self):
        data = self._selected_product_from_table(self.table_prices)
        if not data:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return

        product = self._products_by_id.get(int(data["id"]), {})
        dlg = PriceDialog(
            self,
            product_name=product.get("name") or data["name"],
            price=float(product.get("price", 0.0) or 0.0),
            cost_price=float(product.get("cost_price", 0.0) or 0.0),
            min_stock=int(product.get("min_stock", 0) or 0),
        )
        if dlg.exec() != QDialog.Accepted:
            return

        price, cost_price, min_stock = dlg.values()
        try:
            payload = self._product_update_payload(
                product,
                price=price,
                cost_price=cost_price,
                min_stock=min_stock,
            )
            self.client.update_product(product_id=int(data["id"]), **payload)
            self.load_products()
            if self.bus:
                self.bus.products_changed.emit()
        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def adjust_stock(self, data=None):
        if isinstance(data, bool):
            data = None
        data = data or self._selected_product()
        if not data:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return

        dlg = StockDialog(self, product_name=data["name"])
        if dlg.exec() != QDialog.Accepted:
            return

        delta, reason = dlg.values()

        try:
            self.client.adjust_stock(
                product_id=data["id"],
                delta=delta,
                reason=reason,
            )
            self.load_products()

            if self.bus:
                self.bus.stock_changed.emit()
                self.bus.products_changed.emit()

        except Exception as e:
            QMessageBox.critical(self, "Erro", str(e))
