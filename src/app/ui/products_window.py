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
    QComboBox,
    QFileDialog,
    QCheckBox,
    QDialogButtonBox,
)
from PySide6.QtCore import Qt
import httpx
import sqlite3
import random
import string
from datetime import datetime
from pathlib import Path

from app.clients.api_client import ApiClient
from app.core.config import settings
from app.ui.product_dialog import ProductDialog
from app.ui.stock_dialog import StockDialog
from app.utils.showcase_export import write_showcase_report


class ReferenceManagerPage(QWidget):
    """CRUD simples para cadastros auxiliares do módulo de produtos."""

    def __init__(self, kind: str, title: str, hint: str, product_column: str | None = None):
        super().__init__()
        self.kind = kind
        self.product_column = product_column or kind
        self._selected_id: int | None = None
        self._ensure_table()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QLabel(title)
        header.setStyleSheet("font-size: 18px; font-weight: 800; color: #f8fafc;")
        layout.addWidget(header)

        subtitle = QLabel(hint)
        subtitle.setStyleSheet("color: #94a3b8;")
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
        btn_import = QPushButton("Carregar produtos cadastrados")
        btn_new.clicked.connect(self.clear_form)
        btn_save.clicked.connect(self.save)
        btn_delete.clicked.connect(self.delete_selected)
        btn_refresh.clicked.connect(self.load)
        btn_import.clicked.connect(self.import_from_products)
        actions.addWidget(btn_new)
        actions.addWidget(btn_save)
        actions.addWidget(btn_delete)
        actions.addStretch(1)
        actions.addWidget(btn_import)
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

    def _product_columns(self) -> set[str]:
        conn = self._connect()
        try:
            rows = conn.execute("PRAGMA table_info(products)").fetchall()
            return {str(row[1]) for row in rows}
        finally:
            conn.close()

    def _values_from_products(self) -> set[str]:
        columns = self._product_columns()
        values: set[str] = set()
        conn = self._connect()
        try:
            if self.product_column in columns:
                rows = conn.execute(
                    f"SELECT DISTINCT {self.product_column} FROM products WHERE {self.product_column} IS NOT NULL"
                ).fetchall()
                for (raw,) in rows:
                    text = str(raw or "").strip()
                    if not text:
                        continue
                    if self.kind == "attribute":
                        for part in text.split(","):
                            part = part.strip()
                            if part:
                                values.add(part)
                    else:
                        values.add(text)

            if self.kind == "category" and "type" in columns:
                rows = conn.execute("SELECT DISTINCT type FROM products WHERE type IS NOT NULL").fetchall()
                for (raw,) in rows:
                    text = str(raw or "").strip()
                    if text and text.lower() not in {"product", "produto"}:
                        values.add(text)
        finally:
            conn.close()
        return values

    def import_from_products(self, *, silent: bool = False):
        values = sorted(self._values_from_products(), key=str.casefold)
        if not values:
            if not silent:
                QMessageBox.information(self, "Cadastros auxiliares", "Nenhuma opção encontrada nos produtos cadastrados.")
            return

        now = datetime.now().isoformat()
        inserted = 0
        conn = self._connect()
        try:
            for value in values:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO product_reference_data (kind, name, description, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (self.kind, value, "Importado dos produtos cadastrados", now),
                )
                inserted += int(cur.rowcount or 0)
            conn.commit()
        finally:
            conn.close()

        self.load()
        if not silent:
            QMessageBox.information(
                self,
                "Cadastros auxiliares",
                f"Opções carregadas dos produtos.\n\nNovas opções inseridas: {inserted}",
            )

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
        self._menu_items_by_key: dict[str, QListWidgetItem] = {}
        self._active_menu_key = "purchase"

        self.setObjectName("ProductsWindow")
        self.setStyleSheet("""
            QWidget#ProductsWindow {
                background: #020617;
                color: #e5e7eb;
            }
            QWidget#ProductsWindow QLabel {
                color: #e5e7eb;
                background: transparent;
            }
            QWidget#ProductsWindow QTableWidget {
                background-color: #0f172a;
                color: #e5e7eb;
                gridline-color: #1e293b;
                alternate-background-color: #111827;
                border: 1px solid #334155;
                border-radius: 8px;
            }
            QWidget#ProductsWindow QTableWidget::item {
                color: #e5e7eb;
                padding: 6px 8px;
            }
            QWidget#ProductsWindow QTableWidget::item:selected {
                background: #0ea5e9;
                color: #ffffff;
            }
            QWidget#ProductsWindow QHeaderView::section {
                background-color: #111827;
                color: #bae6fd;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid #334155;
                padding: 6px 8px;
            }
            QWidget#ProductsWindow QLineEdit,
            QWidget#ProductsWindow QSpinBox,
            QWidget#ProductsWindow QDoubleSpinBox {
                background: #020617;
                color: #f8fafc;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 6px;
                selection-background-color: #0ea5e9;
                selection-color: #ffffff;
                placeholder-text-color: #64748b;
            }
            QWidget#ProductsWindow QPushButton {
                background: #0ea5e9;
                color: #ffffff;
                border: none;
                border-radius: 8px;
                padding: 8px 12px;
                font-weight: 800;
            }
            QWidget#ProductsWindow QPushButton:hover {
                background: #0284c7;
            }
        """)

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

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "Nome", "SKU", "Estoque", "Cor / Tamanho"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)

        actions = QHBoxLayout()

        btn_stock = QPushButton("Ajustar estoque")
        btn_stock.clicked.connect(self.adjust_stock)

        btn_buy = QPushButton("Compra / Entrada")
        btn_buy.clicked.connect(lambda: self._show_menu_page("purchase"))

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

        btn_export_showcase = QPushButton("Exportar vitrine")
        btn_export_showcase.clicked.connect(self.export_showcase_catalog)

        actions.addWidget(btn_stock)
        actions.addWidget(btn_buy)
        actions.addWidget(btn_labels)
        actions.addWidget(btn_new)
        actions.addWidget(btn_edit)
        actions.addWidget(btn_delete)
        actions.addStretch(1)
        actions.addWidget(btn_export_showcase)
        actions.addWidget(btn_refresh)

        self.page_products_layout.addLayout(actions)
        self.table.itemDoubleClicked.connect(lambda *_: self.edit_selected())
        self.page_products_layout.addWidget(self.table)
        self.stack.addWidget(self.page_products)

        self.reference_pages = {
            "category": ReferenceManagerPage(
                "category",
                "Categorias",
                "Cadastre grupos para organizar produtos por tipo ou família.",
                "category",
            ),
            "brand": ReferenceManagerPage(
                "brand",
                "Marcas",
                "Cadastre marcas e fabricantes usados no catálogo.",
                "brand",
            ),
            "collection": ReferenceManagerPage(
                "collection",
                "Coleções",
                "Cadastre coleções, campanhas ou linhas sazonais.",
                "collection",
            ),
            "attribute": ReferenceManagerPage(
                "attribute",
                "Atributos",
                "Cadastre atributos como material, linha, gênero ou acabamento.",
                "attributes",
            ),
            "unit": ReferenceManagerPage(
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

        self._show_menu_page("purchase")
        self._connect_bus_events()

    def _connect_bus_events(self):
        if not self.bus:
            return
        if hasattr(self.bus, "products_changed"):
            self.bus.products_changed.connect(self.load_products)
        if hasattr(self.bus, "stock_changed"):
            self.bus.stock_changed.connect(self.load_products)

    def _emit_bus_event(self, event_name: str, *args, **kwargs):
        if not self.bus:
            return
        if hasattr(self.bus, "emit"):
            self.bus.emit(event_name, *args, **kwargs)
            return
        signal = getattr(self.bus, event_name, None)
        if hasattr(signal, "emit"):
            signal.emit(*args)

    def showEvent(self, event):
        super().showEvent(event)
        self.load_products()

    def _build_sidebar(self):
        frame = QFrame()
        frame.setObjectName("ProductsSidebar")
        frame.setFixedWidth(240)
        frame.setStyleSheet("QFrame { background: #0f172a; border: 1px solid #1e293b; border-radius: 12px; }")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        title = QLabel("Produtos")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #bae6fd; padding: 10px 8px; background: #082f49; border-radius: 10px;")
        lay.addWidget(title)

        btn_home = QPushButton("Home")
        btn_home.setStyleSheet(
            "QPushButton { background:#020617; color:#f8fafc; border:1px solid #334155; border-radius:8px; padding:10px; font-weight:700; }"
            "QPushButton:hover { background:#1e293b; }"
        )
        btn_home.clicked.connect(self._go_home)
        lay.addWidget(btn_home)

        self.menu = QListWidget()

        def add_section(text: str):
            item = QListWidgetItem(text.upper())
            item.setData(Qt.UserRole, ("", "section"))
            item.setFlags(Qt.NoItemFlags)
            self.menu.addItem(item)

        def add_menu_item(text: str, key: str, kind: str = "page"):
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, (key, kind))
            self.menu.addItem(item)
            self._menu_items_by_key[key] = item

        self.menu.setStyleSheet("""
            QListWidget { background: transparent; border: none; color: #e5e7eb; }
            QListWidget::item { padding: 10px 8px; color: #cbd5e1; border-radius: 8px; }
            QListWidget::item:disabled { color:#64748b; font-size:11px; font-weight:800; }
            QListWidget::item:selected { background: #0ea5e9; color: #ffffff; font-weight: 700; }
        """)
        add_section("Fluxo de estoque")
        add_menu_item("Compra / Entrada", "purchase")
        add_menu_item("Registrar entrada", "register_entry", "action")
        add_menu_item("Novo produto", "new_product", "action")
        add_menu_item("Imprimir etiqueta", "labels", "action")
        add_menu_item("Exportar vitrine", "export_showcase", "action")
        add_menu_item("Atualizar lista", "refresh", "action")
        add_menu_item("Estoque atual", "stock")
        add_menu_item("Preços", "prices")

        add_section("Cadastros auxiliares")
        add_menu_item("Categorias", "category")
        add_menu_item("Marcas", "brand")
        add_menu_item("Coleções", "collection")
        add_menu_item("Atributos", "attribute")
        add_menu_item("Unidade de Medida", "unit")
        self.menu.itemClicked.connect(self._on_menu_item_clicked)
        lay.addWidget(self.menu, 1)
        return frame

    def _go_home(self):
        if self.go_home_callback:
            self.go_home_callback()
        else:
            self.hide()

    def _on_menu_item_clicked(self, item: QListWidgetItem):
        key, kind = item.data(Qt.UserRole) or ("", "")
        if kind == "action":
            self._run_sidebar_action(key)
            self._select_menu_key(self._active_menu_key)
            return
        self._show_menu_page(key)

    def _select_menu_key(self, key: str):
        item = self._menu_items_by_key.get(key)
        if item is not None:
            self.menu.setCurrentItem(item)

    def _show_menu_page(self, key: str):
        if key in self.reference_pages:
            self.reference_pages[key].import_from_products(silent=True)
            self.stack.setCurrentWidget(self.reference_pages[key])
        elif key == "purchase":
            self.load_products()
            self.stack.setCurrentWidget(self.page_purchase)
        elif key == "stock":
            self.load_products()
            self.stack.setCurrentWidget(self.page_products)
        elif key == "prices":
            self.load_products()
            self.stack.setCurrentWidget(self.page_prices)
        else:
            return

        self._active_menu_key = key
        self._select_menu_key(key)

    def _run_sidebar_action(self, key: str):
        if key == "register_entry":
            data = self._selected_product_for_entry()
            if not data:
                self._show_menu_page("purchase")
                QMessageBox.information(self, "Entrada de estoque", "Selecione um produto para registrar a entrada.")
                return
            self.adjust_stock(data, entry_mode=True)
        elif key == "new_product":
            self.create_new()
            self._show_menu_page("purchase")
        elif key == "refresh":
            self.load_products()
        elif key == "export_showcase":
            self.export_showcase_catalog()
        elif key == "labels":
            self.print_selected_product_label()

    def print_selected_product_label(self):
        data = self._selected_product_for_entry()
        if not data:
            QMessageBox.warning(self, "Etiqueta", "Selecione um produto para imprimir a etiqueta.")
            return
        self._emit_bus_event("print_product_label", data.get("id"))

    def _build_purchase_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Compra / Entrada")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #f8fafc;")
        layout.addWidget(title)

        subtitle = QLabel("Selecione um produto e registre entrada de estoque com motivo de compra ou ajuste.")
        subtitle.setStyleSheet("color: #94a3b8;")
        layout.addWidget(subtitle)

        actions = QHBoxLayout()
        btn_entry = QPushButton("Registrar entrada")
        btn_new = QPushButton("Novo produto")
        btn_edit = QPushButton("Editar produto")
        btn_delete = QPushButton("Excluir")
        btn_export_showcase = QPushButton("Exportar vitrine")
        btn_refresh = QPushButton("Atualizar")
        btn_entry.clicked.connect(self.adjust_stock_from_purchase)
        btn_new.clicked.connect(self.create_new)
        btn_edit.clicked.connect(self.edit_selected)
        btn_delete.clicked.connect(self.delete_selected)
        btn_export_showcase.clicked.connect(self.export_showcase_catalog)
        btn_refresh.clicked.connect(self.load_products)
        actions.addWidget(btn_entry)
        actions.addWidget(btn_new)
        actions.addWidget(btn_edit)
        actions.addWidget(btn_delete)
        actions.addStretch(1)
        actions.addWidget(btn_export_showcase)
        actions.addWidget(btn_refresh)
        layout.addLayout(actions)

        self.table_purchase = QTableWidget(0, 6)
        self.table_purchase.setHorizontalHeaderLabels(["ID", "Nome", "SKU", "Estoque", "Cor / Tamanho", "Custo"])
        self._setup_product_table(self.table_purchase)
        self.table_purchase.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table_purchase.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table_purchase.itemDoubleClicked.connect(lambda *_: self.adjust_stock_from_purchase())
        layout.addWidget(self.table_purchase, 1)
        return page

    def _build_prices_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Preços")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #f8fafc;")
        layout.addWidget(title)

        subtitle = QLabel("Edite preço de custo, preço de venda e estoque mínimo.")
        subtitle.setStyleSheet("color: #94a3b8;")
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
        self.table_prices.itemDoubleClicked.connect(lambda *_: self.edit_price_selected())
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
        current = self.stack.currentWidget()
        table = self.table
        if current == self.page_purchase:
            table = self.table_purchase
        elif current == self.page_prices:
            table = self.table_prices

        row = table.currentRow()
        if row < 0:
            return None
        return int(table.item(row, 0).text())

    def _selected_product_detail(self) -> dict | None:
        product_id = self._selected_product_id()
        if product_id is None:
            return None
        cached = self._products_by_id.get(product_id)
        if cached:
            return self._product_update_payload(cached, id=product_id)

        row = self.table.currentRow()
        if row >= 0:
            return self._row_data(row)
        return None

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
        grade_qty_map = cached.get("size_qty_map") or cached.get("color_qty_map")
        data = {
            "id": product_id,
            "name": cached.get("name", self.table.item(row, 1).text()),
            "sku": cached.get("sku", self.table.item(row, 2).text() or None),
            "price": float(cached.get("price", 0.0) or 0.0),
            "cost_price": float(cached.get("cost_price", 0.0) or 0.0),
            "stock_qty": int(cached.get("stock_qty", 0) or 0),
            "min_stock": int(cached.get("min_stock", 0) or 0),
            "type": cached.get("type") or "product",
            "ncm_code": cached.get("ncm_code"),
            "ipi_rate": float(cached.get("ipi_rate", 0.0) or 0.0),
            "icms_rate": float(cached.get("icms_rate", 0.0) or 0.0),
            "grade": cached.get("grade"),
            "color": cached.get("color"),
            "barcode": cached.get("barcode"),
            "has_grade": bool(cached.get("has_grade") or False),
            "size_qty_map": grade_qty_map,
            "color_qty_map": None,
            "photo_path": cached.get("photo_path"),
            "category": cached.get("category"),
            "brand": cached.get("brand"),
            "collection": cached.get("collection"),
            "attributes": cached.get("attributes"),
        }
        return data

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
                self.table.setItem(row, 4, QTableWidgetItem(self._grade_summary_from_product(p)))

            self.table.resizeRowsToContents()
            self._load_purchase_table(products)
            self._load_prices_table(products)
        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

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
            self.table_purchase.setItem(row, 4, QTableWidgetItem(self._grade_summary_from_product(p)))
            self.table_purchase.setItem(row, 5, QTableWidgetItem(f"R$ {float(p.get('cost_price', 0.0) or 0.0):,.2f}"))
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

    def _select_showcase_products(self, products: list[dict]) -> list[dict]:
        unique_products: dict[int, dict] = {}
        for product in products:
            try:
                product_id = int(product.get("id"))
            except Exception:
                continue
            unique_products[product_id] = product

        dlg = QDialog(self)
        dlg.setWindowTitle("Selecionar produtos da vitrine")
        dlg.resize(820, 560)
        layout = QVBoxLayout(dlg)

        info = QLabel("Marque apenas os produtos que devem entrar no relatório. Produtos repetidos são removidos pelo ID.")
        info.setStyleSheet("color: #94a3b8;")
        layout.addWidget(info)

        search = QLineEdit()
        search.setPlaceholderText("Filtrar por nome, SKU, categoria ou marca...")
        layout.addWidget(search)

        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(["Exportar", "ID", "Nome", "SKU", "Categoria", "Marca"])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for col in range(3, table.columnCount()):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(table, 1)
        checked_ids = set(unique_products.keys())

        def sync_current_checks():
            for row in range(table.rowCount()):
                try:
                    product_id = int(table.item(row, 1).text())
                except Exception:
                    continue
                if table.item(row, 0).checkState() == Qt.Checked:
                    checked_ids.add(product_id)
                else:
                    checked_ids.discard(product_id)

        def render():
            sync_current_checks()
            query = (search.text() or "").strip().lower()
            table.setRowCount(0)
            for product in unique_products.values():
                haystack = " ".join(
                    str(product.get(key) or "")
                    for key in ("name", "sku", "category", "brand", "collection", "attributes")
                ).lower()
                if query and query not in haystack:
                    continue

                row = table.rowCount()
                table.insertRow(row)
                check_item = QTableWidgetItem()
                check_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                try:
                    product_id = int(product.get("id"))
                except Exception:
                    product_id = 0
                check_item.setCheckState(Qt.Checked if product_id in checked_ids else Qt.Unchecked)
                table.setItem(row, 0, check_item)
                table.setItem(row, 1, QTableWidgetItem(str(product.get("id"))))
                table.setItem(row, 2, QTableWidgetItem(str(product.get("name") or "")))
                table.setItem(row, 3, QTableWidgetItem(str(product.get("sku") or "")))
                table.setItem(row, 4, QTableWidgetItem(str(product.get("category") or "")))
                table.setItem(row, 5, QTableWidgetItem(str(product.get("brand") or "")))
            table.resizeRowsToContents()

        search.textChanged.connect(render)
        render()

        actions = QHBoxLayout()
        btn_all = QPushButton("Marcar todos")
        btn_none = QPushButton("Desmarcar todos")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)

        def set_all(checked: bool):
            state = Qt.Checked if checked else Qt.Unchecked
            for row in range(table.rowCount()):
                table.item(row, 0).setCheckState(state)
                try:
                    product_id = int(table.item(row, 1).text())
                except Exception:
                    continue
                if checked:
                    checked_ids.add(product_id)
                else:
                    checked_ids.discard(product_id)

        btn_all.clicked.connect(lambda: set_all(True))
        btn_none.clicked.connect(lambda: set_all(False))
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        actions.addWidget(btn_all)
        actions.addWidget(btn_none)
        actions.addStretch(1)
        actions.addWidget(buttons)
        layout.addLayout(actions)

        if dlg.exec() != QDialog.Accepted:
            return []

        sync_current_checks()
        selected_ids: list[int] = []
        for product_id in unique_products:
            if product_id in checked_ids:
                selected_ids.append(product_id)

        selected = [unique_products[product_id] for product_id in selected_ids if product_id in unique_products]
        if not selected:
            QMessageBox.information(self, "Vitrine", "Nenhum produto selecionado para exportar.")
        return selected

    def export_showcase_catalog(self):
        products = list(self._products_by_id.values())
        if not products:
            try:
                products = self.client.list_products()
                self._products_by_id = {
                    int(p.get("id")): p for p in products if p.get("id") is not None
                }
            except Exception as e:
                QMessageBox.critical(self, "Vitrine", self._friendly_error(e))
                return

        if not products:
            QMessageBox.information(self, "Vitrine", "Não há produtos para exportar.")
            return

        products = self._select_showcase_products(products)
        if not products:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar relatório da vitrine",
            "relatorio-vitrine-fthec.pdf",
            "Relatório da vitrine (*.pdf)",
        )
        if not file_path:
            return

        try:
            result = write_showcase_report(file_path, products, catalog_name="Vitrine FTHEC")
        except Exception as e:
            QMessageBox.critical(self, "Vitrine", f"Não foi possível salvar o arquivo:\n{e}")
            return

        QMessageBox.information(
            self,
            "Vitrine",
            f"Arquivo salvo fora do programa.\n\nProdutos: {result['product_count']}\nImagens incluídas: {result['image_count']}\nLocal: {result['path']}",
        )

    def _friendly_error(self, err: Exception) -> str:
        if isinstance(err, httpx.HTTPStatusError):
            try:
                payload = err.response.json()
                detail = payload.get("detail")
                if detail:
                    return str(detail)
            except Exception:
                pass
        if isinstance(err, httpx.RequestError):
            log_dir = Path(settings.app_data_dir) / "logs"
            return (
                "Não foi possível conectar à API local.\n\n"
                f"Endereço: {self.client.base_url}\n"
                "Aguarde alguns segundos e clique em Atualizar. Se continuar, feche e abra o sistema novamente.\n\n"
                f"Pasta de logs: {log_dir}"
            )
        return str(err)

    @staticmethod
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

    @staticmethod
    def _serialize_qty_map(data: dict[str, int]) -> str | None:
        parts = [f"{key}={max(0, int(qty))}" for key, qty in data.items() if key]
        return ",".join(parts) if parts else None

    def _grade_qty_map_from_product(self, product: dict) -> dict[str, int]:
        return self._parse_qty_map(product.get("size_qty_map") or product.get("color_qty_map"))

    def _grade_summary_from_product(self, product: dict, *, max_items: int = 4) -> str:
        grade_map = self._grade_qty_map_from_product(product)
        if not grade_map:
            return "-"
        parts = [f"{grade}: {qty}" for grade, qty in grade_map.items()]
        if len(parts) > max_items:
            parts = parts[:max_items] + [f"+{len(parts) - max_items}"]
        return " | ".join(parts)

    def _normalize_product_payload(self, payload: dict) -> dict | None:
        payload = dict(payload)
        if payload.get("has_grade"):
            grade_map = self._parse_qty_map(payload.get("size_qty_map") or payload.get("color_qty_map"))
            if not grade_map:
                QMessageBox.warning(
                    self,
                    "Grade",
                    "Produto com grade precisa informar o estoque por cor e tamanho. Ex.: Preto / P=10,Preto / M=8.",
                )
                return None
            payload["size_qty_map"] = self._serialize_qty_map(grade_map)
            payload["color_qty_map"] = None
            payload["stock_qty"] = sum(grade_map.values())
        else:
            payload["size_qty_map"] = None
            payload["color_qty_map"] = None
        return payload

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

    def _selected_product_for_entry(self) -> dict | None:
        current = self.stack.currentWidget()
        if current == self.page_purchase:
            return self._selected_product_from_table(self.table_purchase)
        if current == self.page_prices:
            return self._selected_product_from_table(self.table_prices)
        if current == self.page_products:
            return self._selected_product()
        return None

    def _product_update_payload(self, product: dict, **overrides) -> dict:
        grade_qty_map = product.get("size_qty_map") or product.get("color_qty_map")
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
            "category": product.get("category"),
            "brand": product.get("brand"),
            "collection": product.get("collection"),
            "attributes": product.get("attributes"),
            "grade": product.get("grade"),
            "color": product.get("color"),
            "has_grade": bool(product.get("has_grade") or False),
            "size_qty_map": grade_qty_map,
            "color_qty_map": None,
            "barcode": product.get("barcode"),
        }
        payload.update(overrides)
        return payload

    def create_new(self):
        dlg = ProductDialog(self, title="Novo produto", sku=self._generate_unique_sku())
        if dlg.exec() != QDialog.Accepted:
            return

        payload = dlg.values()
        if not payload["name"]:
            QMessageBox.warning(self, "Atenção", "Informe o nome do produto.")
            return
        payload = self._normalize_product_payload(payload)
        if payload is None:
            return

        try:
            self.client.create_product(**payload)
            self.load_products()

            self._emit_bus_event("products_changed")

        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def _generate_unique_sku(self) -> str:
        alphabet = string.ascii_uppercase + string.digits
        existing = {
            str(product.get("sku") or "").strip().upper()
            for product in getattr(self, "_products_by_id", {}).values()
            if str(product.get("sku") or "").strip()
        }
        for _ in range(100):
            sku = "FT-" + "".join(random.choice(alphabet) for _ in range(8))
            if sku not in existing:
                return sku
        return "FT-" + datetime.now().strftime("%Y%m%d%H%M%S")

    def edit_selected(self):
        data = self._selected_product_detail()
        if not data:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return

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
            category=data.get("category") or "",
            brand=data.get("brand") or "",
            collection=data.get("collection") or "",
            attributes=data.get("attributes") or "",
            ncm_code=data.get("ncm_code") or "",
        )

        if dlg.exec() != QDialog.Accepted:
            return

        payload = self._product_update_payload(data, **dlg.values())
        payload = self._normalize_product_payload(payload)
        if payload is None:
            return

        try:
            self.client.update_product(product_id=data["id"], **payload)
            self.load_products()

            self._emit_bus_event("products_changed")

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

            self._emit_bus_event("products_changed")

        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def adjust_stock_from_purchase(self):
        data = self._selected_product_from_table(self.table_purchase)
        if not data:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return
        self.adjust_stock(data, entry_mode=True)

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
            payload = self._normalize_product_payload(payload)
            if payload is None:
                return
            self.client.update_product(product_id=int(data["id"]), **payload)
            self.load_products()
            self._emit_bus_event("products_changed")
        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def adjust_stock(self, data=None, *, entry_mode: bool = False):
        if isinstance(data, bool):
            data = None
        data = data or self._selected_product()
        if not data:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return
        product = self._products_by_id.get(int(data["id"]), data)

        if bool(product.get("has_grade")):
            self._adjust_grade_stock(product, entry_mode=entry_mode)
            return

        dlg = StockDialog(
            self,
            product_name=data["name"],
            mode="entry" if entry_mode else "adjustment",
        )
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

            self._emit_bus_event("stock_changed")
            self._emit_bus_event("products_changed")

        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))

    def _adjust_grade_stock(self, product: dict, *, entry_mode: bool = False):
        grade_map = self._grade_qty_map_from_product(product)
        if not grade_map:
            QMessageBox.warning(
                self,
                "Grade",
                "Este produto está marcado com grade, mas não possui estoque por cor e tamanho. Edite o produto e informe a grade.",
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"{'Entrada de estoque' if entry_mode else 'Ajustar estoque'} - {product.get('name') or ''}")
        form = QFormLayout(dlg)

        cmb_grade = QComboBox()
        for grade, qty in grade_map.items():
            cmb_grade.addItem(f"{grade} ({qty})", grade)

        sp_qty = QSpinBox()
        if entry_mode:
            sp_qty.setRange(1, 1_000_000)
            sp_qty.setValue(1)
        else:
            sp_qty.setRange(-1_000_000, 1_000_000)
            sp_qty.setValue(0)

        reason = QLineEdit("Compra / Entrada" if entry_mode else "Ajuste")
        form.addRow("Cor / tamanho:", cmb_grade)
        form.addRow("Quantidade:", sp_qty)
        form.addRow("Motivo:", reason)

        btn_save = QPushButton("Aplicar")
        btn_save.clicked.connect(dlg.accept)
        form.addRow(btn_save)

        if dlg.exec() != QDialog.Accepted:
            return

        grade = cmb_grade.currentData() or ""
        delta = int(sp_qty.value())
        if delta == 0:
            QMessageBox.warning(self, "Atenção", "Quantidade não pode ser zero.")
            return
        if delta < 0 and abs(delta) > int(grade_map.get(grade, 0)):
            QMessageBox.warning(self, "Estoque", f"Estoque insuficiente em {grade}.")
            return

        try:
            self.client.adjust_stock(
                product_id=int(product["id"]),
                delta=delta,
                reason=reason.text().strip() or ("Compra / Entrada" if entry_mode else "Ajuste"),
                grade=grade,
            )
            self.load_products()
            self._emit_bus_event("stock_changed")
            self._emit_bus_event("products_changed")
        except Exception as e:
            QMessageBox.critical(self, "Erro", self._friendly_error(e))
