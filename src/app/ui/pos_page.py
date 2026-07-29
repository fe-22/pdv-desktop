from __future__ import annotations
import calendar
import sqlite3
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRect, QSizeF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QKeySequence, QPageLayout, QPageSize, QPainter, QPixmap, QShortcut
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QMessageBox,
    QSpinBox,
    QAbstractItemView,
    QHeaderView,
    QComboBox,
    QDoubleSpinBox,
    QDialog,
    QFormLayout,
    QDialogButtonBox,
    QTabWidget,
)

from app.clients.api_client import ApiClient
from app.core.auth import current_session
from app.core.config import settings
from app.core.printer import (
    gerar_comprovante_devolucao_carne_texto,
    gerar_credito_cliente_texto,
    gerar_fechamento_caixa_texto,
    gerar_recibo_texto,
    gerar_resumo_vendas_dia_texto,
    gerar_sangria_caixa_texto,
)
from app.core.qr_code import make_qr_matrix
from app.ui.manual_purchase_page import ManualPurchasePage
from app.ui.customers_window import CustomersWindow
from app.ui.sale_exchange_dialog import SaleExchangeDialog
from app.ui.delivery_page import delivery_code, ensure_delivery_schema


COUPON_PAPER_WIDTH_MM = 80
COUPON_PAPER_HEIGHT_MM = 90
COUPON_MARGIN_MM = 0.0
COUPON_FONT_SIZE = 7
COUPON_COLUMNS = 48


class PosPage(QWidget):
    """
    PDV/CAIXA (Opção B):
    - Busca por nome/SKU
    - Enter no campo busca adiciona o item selecionado (ou o primeiro da lista)
    - Duplo clique na lista adiciona
    - Carrinho com edição de quantidade (duplo clique), remover por botão X, total de itens
    - Finaliza venda e emite evento de estoque
    - Recarrega lista quando evento de produtos/estoque mudar
    """

    def __init__(self, api_base_url: str, bus=None):
        super().__init__()
        self.client = ApiClient(api_base_url)
        self.bus = bus

        # dados em memória
        self.all_products: list[dict] = []
        self.filtered_products: list[dict] = []
        self.cart: list[dict] = []  # {product_id, name, qty, unit_price}
        self.current_cash_session_id: int | None = None
        self.current_customer_id: int | None = None
        self._product_cache_by_id: dict[int, dict] = {}
        self._last_coupon_text: str | None = None
        self._last_coupon_qr_payload: str | None = None
        self._last_delivery_label_text: str | None = None
        self._last_delivery_qr_payload: str | None = None
        self._selected_credit: dict | None = None
        self._db_path = settings.db_file_path

        # eventos (atualização)
        if self.bus:
            self.bus.products_changed.connect(self.reload_products)
            self.bus.stock_changed.connect(self.reload_products)
            if hasattr(self.bus, "people_changed"):
                self.bus.people_changed.connect(self._on_people_changed)
            elif hasattr(self.bus, "subscribe"):
                self.bus.subscribe("people_changed", self._on_people_changed)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(12)

        # =========================
        # LEFT: produtos + busca
        # =========================
        left = QVBoxLayout()
        left.setSpacing(8)

        left.addWidget(QLabel("Buscar produto:"))
        self.search = QLineEdit()
        self.search.setMinimumWidth(520)
        self.search.setPlaceholderText("Digite nome ou SKU... (Enter = adicionar)")
        self.search.textChanged.connect(self.apply_filter)
        self.search.returnPressed.connect(self.add_best_match_to_cart)  # ENTER = adicionar
        left.addWidget(self.search)

        row_barcode = QHBoxLayout()
        row_barcode.addWidget(QLabel("Leitor código de barras:"))
        self.ed_barcode = QLineEdit()
        self.ed_barcode.setPlaceholderText("Bipe o código e pressione Enter...")
        self.ed_barcode.returnPressed.connect(self.add_by_barcode)
        row_barcode.addWidget(self.ed_barcode)
        left.addLayout(row_barcode)

        row_qty = QHBoxLayout()
        row_qty.setSpacing(8)
        row_qty.addWidget(QLabel("Qtd ao adicionar:"))
        self.sp_qty = QSpinBox()
        self.sp_qty.setRange(1, 9999)
        self.sp_qty.setValue(1)
        row_qty.addWidget(self.sp_qty)
        row_qty.addStretch(1)
        left.addLayout(row_qty)

        self.tbl_products = QTableWidget(0, 6)
        self.tbl_products.setMinimumWidth(520)
        self.tbl_products.setHorizontalHeaderLabels(["Foto", "ID", "Nome", "SKU", "Preço", "Estoque"])
        self.tbl_products.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_products.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_products.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_products.setAlternatingRowColors(True)
        self.tbl_products.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.tbl_products.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tbl_products.setStyleSheet("""
            QTableWidget {
                background: #ffffff;
                alternate-background-color: #f8fafc;
                color: #111827;
                gridline-color: #e5e7eb;
                border: 1px solid #cbd5e1;
                border-radius: 8px;
            }
            QTableWidget::item {
                color: #111827;
                padding: 4px;
            }
            QTableWidget::item:selected,
            QTableWidget::item:focus {
                background: #dbeafe;
                color: #111827;
            }
            QHeaderView::section {
                background: #f1f5f9;
                color: #111827;
                border: none;
                border-bottom: 1px solid #cbd5e1;
                padding: 6px;
                font-weight: 700;
            }
        """)
        self.tbl_products.setSortingEnabled(False)
        self.tbl_products.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_products.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)  # Nome estica
        self.tbl_products.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tbl_products.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tbl_products.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tbl_products.verticalHeader().setVisible(False)
        self.tbl_products.cellDoubleClicked.connect(self.add_selected_to_cart)
        self.tbl_products.itemSelectionChanged.connect(self.update_selected_photo_preview)
        left.addWidget(self.tbl_products, 1)
        left.addSpacing(8)

        self.lbl_product_photo = QLabel("Sem foto")
        self.lbl_product_photo.setFixedSize(130, 130)
        self.lbl_product_photo.setAlignment(Qt.AlignCenter)
        self.lbl_product_photo.setStyleSheet("border: 1px solid #334155; border-radius: 8px; color: #94a3b8;")
        left.addWidget(self.lbl_product_photo, alignment=Qt.AlignLeft)

        btn_add = QPushButton("Adicionar ao carrinho (Enter)")
        btn_add.clicked.connect(self.add_selected_to_cart)
        left.addWidget(btn_add)

        btn_price_query = QPushButton("Consulta preço (F4)")
        btn_price_query.clicked.connect(self.open_price_query_dialog)
        left.addWidget(btn_price_query)
        self.shortcut_price_query = QShortcut(QKeySequence("F4"), self)
        self.shortcut_price_query.activated.connect(self.open_price_query_dialog)

        btn_manual_item = QPushButton("Produto sem cadastro (F8)")
        btn_manual_item.clicked.connect(self.open_manual_item_dialog)
        left.addWidget(btn_manual_item)
        self.shortcut_manual_item = QShortcut(QKeySequence("F8"), self)
        self.shortcut_manual_item.activated.connect(self.open_manual_item_dialog)

        # =========================
        # RIGHT: carrinho
        # =========================
        right = QVBoxLayout()
        right.setSpacing(8)

        right.addWidget(QLabel("Carrinho:"))

        self.tbl_cart = QTableWidget(0, 3)
        self.tbl_cart.setHorizontalHeaderLabels(["Produto", "Qtd", "Remover"])
        self.tbl_cart.setEditTriggers(QAbstractItemView.DoubleClicked)  # Qtd editável
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl_cart.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_cart.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_cart.verticalHeader().setVisible(False)
        right.addWidget(self.tbl_cart, 1)

        # conecta AGORA (depois de criar tbl_cart)
        self.tbl_cart.itemChanged.connect(self.on_cart_qty_changed)

        # total
        self.lbl_total = QLabel("Total itens: 0")
        self.lbl_total.setAlignment(Qt.AlignRight)
        right.addWidget(self.lbl_total)

        self.lbl_total_value = QLabel("Total da venda: R$ 0,00")
        self.lbl_total_value.setAlignment(Qt.AlignRight)
        right.addWidget(self.lbl_total_value)

        finance_box = QVBoxLayout()
        row_customer = QHBoxLayout()
        row_customer.addWidget(QLabel("Cliente:"))
        self.cmb_customer = QComboBox()
        self.cmb_customer.currentIndexChanged.connect(self.on_customer_changed)
        row_customer.addWidget(self.cmb_customer, 1)
        btn_new_customer = QPushButton("Cadastrar cliente")
        btn_new_customer.clicked.connect(self.open_customers_window)
        row_customer.addWidget(btn_new_customer)
        btn_consignment = QPushButton("Consignação")
        btn_consignment.clicked.connect(self.open_consignment_pdv_dialog)
        row_customer.addWidget(btn_consignment)
        finance_box.addLayout(row_customer)
        self.lbl_customer_selected = QLabel("Cliente da venda: Consumidor Final")
        self.lbl_customer_selected.setStyleSheet("color:#93c5fd; font-weight:700;")
        finance_box.addWidget(self.lbl_customer_selected)

        row_payment = QHBoxLayout()
        row_payment.addWidget(QLabel("Pagamento:"))
        self.cmb_payment = QComboBox()
        self.cmb_payment.addItems(["Dinheiro", "Pix", "Cartão", "Carnê", "Vale Crédito"])
        self.cmb_payment.currentTextChanged.connect(self.on_payment_changed)
        row_payment.addWidget(self.cmb_payment)
        finance_box.addLayout(row_payment)
        self.lbl_credit_selected = QLabel("Vale crédito: nenhum")
        self.lbl_credit_selected.setStyleSheet("color:#fbbf24; font-weight:700;")
        finance_box.addWidget(self.lbl_credit_selected)
        self.lbl_customer_financial = QLabel("Situação do cliente: selecione um cliente")
        self.lbl_customer_financial.setStyleSheet("color:#cbd5e1; font-weight:700;")
        self.lbl_customer_financial.setWordWrap(True)
        finance_box.addWidget(self.lbl_customer_financial)

        row_sale_type = QHBoxLayout()
        row_sale_type.addWidget(QLabel("Tipo venda:"))
        self.cmb_sale_type = QComboBox()
        self.cmb_sale_type.addItems(["Balcão", "Delivery", "Retirada"])
        self.cmb_sale_type.currentTextChanged.connect(self.on_sale_type_changed)
        row_sale_type.addWidget(self.cmb_sale_type)
        finance_box.addLayout(row_sale_type)

        self.delivery_widget = QWidget()
        delivery_form = QFormLayout(self.delivery_widget)
        delivery_form.setContentsMargins(0, 0, 0, 0)
        self.ed_delivery_phone = QLineEdit()
        self.ed_delivery_phone.setPlaceholderText("Telefone do cliente")
        self.ed_delivery_address = QLineEdit()
        self.ed_delivery_address.setPlaceholderText("Rua, número, bairro, cidade")
        self.ed_delivery_reference = QLineEdit()
        self.ed_delivery_reference.setPlaceholderText("Complemento / referência")
        self.ed_delivery_carrier = QLineEdit()
        self.ed_delivery_carrier.setPlaceholderText("Motoboy / transportadora / retirada app")
        self.sp_delivery_freight = QDoubleSpinBox()
        self.sp_delivery_freight.setRange(0.0, 999999.99)
        self.sp_delivery_freight.setDecimals(2)
        self.sp_delivery_freight.setPrefix("R$ ")
        self.sp_delivery_freight.valueChanged.connect(self.update_totals)
        self.sp_delivery_packages = QSpinBox()
        self.sp_delivery_packages.setRange(1, 999)
        self.sp_delivery_packages.setValue(1)
        self.ed_delivery_notes = QLineEdit()
        self.ed_delivery_notes.setPlaceholderText("Observações de separação/entrega")
        delivery_form.addRow("Telefone:", self.ed_delivery_phone)
        delivery_form.addRow("Endereço:", self.ed_delivery_address)
        delivery_form.addRow("Referência:", self.ed_delivery_reference)
        delivery_form.addRow("Transportador:", self.ed_delivery_carrier)
        delivery_form.addRow("Frete:", self.sp_delivery_freight)
        delivery_form.addRow("Volumes:", self.sp_delivery_packages)
        delivery_form.addRow("Obs.:", self.ed_delivery_notes)
        finance_box.addWidget(self.delivery_widget)

        row_cash = QHBoxLayout()
        self.lbl_cash_received = QLabel("Valor recebido:")
        row_cash.addWidget(self.lbl_cash_received)
        self.sp_cash_received = QDoubleSpinBox()
        self.sp_cash_received.setRange(0.0, 9999999.99)
        self.sp_cash_received.setDecimals(2)
        self.sp_cash_received.setSingleStep(1.0)
        self.sp_cash_received.setPrefix("R$ ")
        self.sp_cash_received.valueChanged.connect(self.update_totals)
        row_cash.addWidget(self.sp_cash_received)
        self.lbl_cash_change = QLabel("Troco: R$ 0,00")
        self.lbl_cash_change.setAlignment(Qt.AlignRight)
        self.lbl_cash_change.setStyleSheet("color:#22c55e; font-weight:700;")
        row_cash.addWidget(self.lbl_cash_change, 1)
        finance_box.addLayout(row_cash)

        row_terms = QHBoxLayout()
        row_terms.addWidget(QLabel("Parcelas:"))
        self.sp_installments = QSpinBox()
        self.sp_installments.setRange(1, 60)
        self.sp_installments.setValue(1)
        self.sp_installments.setEnabled(False)
        self.sp_installments.valueChanged.connect(self.update_totals)
        row_terms.addWidget(self.sp_installments)

        row_terms.addWidget(QLabel("Juros (%):"))
        self.sp_interest = QDoubleSpinBox()
        self.sp_interest.setRange(0.0, 100.0)
        self.sp_interest.setDecimals(2)
        self.sp_interest.setSingleStep(0.5)
        self.sp_interest.setValue(0.0)
        self.sp_interest.setEnabled(False)
        self.sp_interest.valueChanged.connect(self.update_totals)
        row_terms.addWidget(self.sp_interest)
        finance_box.addLayout(row_terms)

        self.lbl_total_with_interest = QLabel("Total com juros: R$ 0,00")
        self.lbl_total_with_interest.setAlignment(Qt.AlignRight)
        finance_box.addWidget(self.lbl_total_with_interest)
        self.lbl_installment_value = QLabel("Valor da parcela: R$ 0,00")
        self.lbl_installment_value.setAlignment(Qt.AlignRight)
        finance_box.addWidget(self.lbl_installment_value)
        right.addLayout(finance_box)

        self.lbl_cash_session = QLabel("Caixa: fechado")
        self.lbl_cash_session.setAlignment(Qt.AlignRight)
        self.lbl_cash_session.setStyleSheet("color:#f97316; font-weight:700;")
        right.addWidget(self.lbl_cash_session)

        # ações
        row_cash_actions = QHBoxLayout()
        row_cart_actions = QHBoxLayout()
        btn_open_cash = QPushButton("Abrir caixa")
        btn_open_cash.clicked.connect(self.open_cash_session)
        btn_close_cash = QPushButton("Fechar caixa")
        btn_close_cash.clicked.connect(self.close_cash_session)
        btn_day_summary = QPushButton("Resumo do dia")
        btn_day_summary.clicked.connect(self.print_day_sales_summary)
        btn_withdrawal = QPushButton("Sangria")
        btn_withdrawal.clicked.connect(self.open_cash_withdrawal_dialog)
        btn_remove = QPushButton("Remover selecionado")
        btn_remove.clicked.connect(self.remove_selected_from_cart)
        btn_clear = QPushButton("Limpar carrinho")
        btn_clear.clicked.connect(self.clear_cart)
        btn_expense = QPushButton("Entrada de despesas")
        btn_expense.clicked.connect(self.open_manual_expense)
        btn_exchange = QPushButton("Troca/Devolução")
        btn_exchange.clicked.connect(self.open_return_dialog)
        btn_credit = QPushButton("Vale crédito")
        btn_credit.clicked.connect(self.open_apply_credit_dialog)
        btn_gift = QPushButton("Comprar vale presente")
        btn_gift.clicked.connect(self.open_gift_card_dialog)

        for button in (
            btn_open_cash,
            btn_close_cash,
            btn_day_summary,
            btn_withdrawal,
            btn_expense,
            btn_remove,
            btn_clear,
            btn_exchange,
            btn_credit,
            btn_gift,
        ):
            button.setMinimumWidth(128)

        row_cash_actions.addWidget(btn_open_cash)
        row_cash_actions.addWidget(btn_close_cash)
        row_cash_actions.addWidget(btn_day_summary)
        row_cash_actions.addWidget(btn_withdrawal)
        row_cash_actions.addWidget(btn_expense)
        row_cart_actions.addWidget(btn_remove)
        row_cart_actions.addWidget(btn_clear)
        row_cart_actions.addWidget(btn_exchange)
        row_cart_actions.addWidget(btn_credit)
        row_cart_actions.addWidget(btn_gift)
        right.addLayout(row_cash_actions)
        right.addLayout(row_cart_actions)

        btn_finalize = QPushButton("Finalizar venda")
        btn_finalize.clicked.connect(self.finalize_sale)
        right.addWidget(btn_finalize)

        btn_print_coupon = QPushButton("Imprimir cupom")
        btn_print_coupon.clicked.connect(self.print_last_coupon)
        right.addWidget(btn_print_coupon)

        root.addLayout(left, 3)
        root.addLayout(right, 2)

        # carga inicial
        self._ensure_cash_tables()
        self._ensure_customer_purchase_table()
        self._ensure_consignment_schema()
        self._ensure_financial_receivables_table()
        ensure_delivery_schema(self._db_path)
        self._load_open_cash_session()
        self.reload_products()
        self.reload_customers()
        self.render_cart()
        self.on_sale_type_changed()
        self.search.setFocus()

    def _parse_qty_map(self, raw: str | None) -> dict[str, int]:
        out: dict[str, int] = {}
        txt = (raw or "").strip()
        if not txt:
            return out
        for part in txt.split(","):
            token = part.strip()
            if not token or "=" not in token:
                continue
            k, v = token.split("=", 1)
            key = k.strip()
            if not key:
                continue
            try:
                out[key] = max(0, int(float(v.strip().replace(",", "."))))
            except Exception:
                out[key] = 0
        return out

    def _pick_grade_for_product(self, product: dict) -> tuple[str | None, str | None] | None:
        has_grade = bool(product.get("has_grade") or False)
        if not has_grade:
            return ("", "")

        grade_map = self._parse_qty_map(product.get("size_qty_map")) or self._parse_qty_map(product.get("color_qty_map"))
        grades = [k for k, v in grade_map.items() if int(v) > 0]

        dlg = QDialog(self)
        dlg.setWindowTitle("Selecionar cor / tamanho")
        lay = QFormLayout(dlg)
        cb_grade = QComboBox()

        cb_grade.addItem("Selecione a cor / tamanho", "")
        for grade in grades:
            cb_grade.addItem(f"{grade} ({grade_map[grade]})", grade)

        lay.addRow("Cor / tamanho:", cb_grade)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)

        if dlg.exec() != QDialog.Accepted:
            return None

        grade = cb_grade.currentData() or ""
        if not grade:
            QMessageBox.warning(self, "Cor / tamanho", "Selecione a cor / tamanho do produto.")
            return None
        return grade, ""

    def _ensure_cash_tables(self):
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cash_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opened_at TEXT NOT NULL,
                opened_by TEXT,
                opening_cash REAL NOT NULL DEFAULT 0,
                cash_sales_total REAL NOT NULL DEFAULT 0,
                closed_at TEXT,
                closing_cash REAL,
                expected_cash REAL,
                diff_value REAL,
                manager_id TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cash_session_sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                sale_id INTEGER,
                payment_method TEXT NOT NULL,
                total REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(session_id, sale_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cash_movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                type TEXT NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                reason TEXT,
                timestamp TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

    def _ensure_customer_purchase_table(self):
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_type TEXT NOT NULL DEFAULT 'Cliente',
                name TEXT NOT NULL,
                phone TEXT,
                email TEXT,
                document TEXT,
                credit_limit REAL NOT NULL DEFAULT 0,
                employee_role TEXT NOT NULL DEFAULT '',
                is_manager INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        for column, definition in (
            ("credit_limit", "REAL NOT NULL DEFAULT 0"),
            ("employee_role", "TEXT NOT NULL DEFAULT ''"),
            ("is_manager", "INTEGER NOT NULL DEFAULT 0"),
        ):
            try:
                conn.execute(f"SELECT {column} FROM people LIMIT 1")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE people ADD COLUMN {column} {definition}")
        conn.execute(
            """
            UPDATE people
               SET employee_role = CASE
                    WHEN person_type = 'Funcionário' AND COALESCE(is_manager, 0) = 1 THEN 'Gerente'
                    WHEN person_type = 'Funcionário' AND TRIM(COALESCE(employee_role, '')) = '' THEN 'Caixa'
                    ELSE COALESCE(employee_role, '')
               END
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER,
                customer_id INTEGER,
                customer_name TEXT,
                product_id INTEGER,
                product_name TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                total_value REAL NOT NULL DEFAULT 0,
                purchased_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_credits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL DEFAULT 'credit',
                customer_id INTEGER,
                customer_name TEXT,
                initial_value REAL NOT NULL DEFAULT 0,
                balance REAL NOT NULL DEFAULT 0,
                origin_sale_id INTEGER,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_credit_movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                credit_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                reason TEXT,
                sale_id INTEGER,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS return_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                sale_item_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                qty INTEGER NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                credit_id INTEGER,
                created_at TEXT NOT NULL
            )
            """
        )
        for column, definition in (
            ("return_method", "TEXT NOT NULL DEFAULT 'credit'"),
            ("reason", "TEXT"),
        ):
            try:
                conn.execute(f"SELECT {column} FROM return_records LIMIT 1")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE return_records ADD COLUMN {column} {definition}")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS exchange_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                sale_item_id INTEGER NOT NULL,
                old_product_id INTEGER,
                old_product_name TEXT,
                new_product_id INTEGER,
                new_product_name TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                old_value REAL NOT NULL DEFAULT 0,
                new_value REAL NOT NULL DEFAULT 0,
                difference_value REAL NOT NULL DEFAULT 0,
                reason TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

    def _ensure_consignment_schema(self):
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reseller_consignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reseller_id INTEGER NOT NULL,
                reseller_name TEXT NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                product_sku TEXT,
                grade TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                unit_price REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Em consignação',
                notes TEXT,
                created_at TEXT NOT NULL,
                closed_at TEXT,
                final_customer_id INTEGER,
                final_customer_name TEXT,
                final_customer_phone TEXT,
                sold_at TEXT
            )
            """
        )
        for column, definition in (
            ("grade", "TEXT"),
            ("final_customer_id", "INTEGER"),
            ("final_customer_name", "TEXT"),
            ("final_customer_phone", "TEXT"),
            ("sold_at", "TEXT"),
        ):
            try:
                conn.execute(f"SELECT {column} FROM reseller_consignments LIMIT 1")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE reseller_consignments ADD COLUMN {column} {definition}")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_reseller_consignments_reseller_status
            ON reseller_consignments (reseller_id, status)
            """
        )
        conn.commit()
        conn.close()

    def _ensure_financial_receivables_table(self):
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS financial_receivables (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER,
                customer_id INTEGER,
                customer_name TEXT NOT NULL,
                installment_no INTEGER NOT NULL DEFAULT 1,
                installment_count INTEGER NOT NULL DEFAULT 1,
                due_date TEXT NOT NULL,
                amount REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'open',
                payment_method TEXT NOT NULL DEFAULT 'carne',
                notes TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT,
                approved_by_manager_id TEXT,
                approved_by_manager_name TEXT,
                approval_reason TEXT,
                approved_at TEXT
            )
            """
        )
        for column, definition in (
            ("approved_by_manager_id", "TEXT"),
            ("approved_by_manager_name", "TEXT"),
            ("approval_reason", "TEXT"),
            ("approved_at", "TEXT"),
            ("paid_amount", "REAL NOT NULL DEFAULT 0"),
            ("remaining_amount", "REAL"),
            ("paid_by", "TEXT"),
        ):
            try:
                conn.execute(f"SELECT {column} FROM financial_receivables LIMIT 1")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE financial_receivables ADD COLUMN {column} {definition}")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_financial_receivables_sale_installment
            ON financial_receivables (sale_id, installment_no)
            WHERE sale_id IS NOT NULL
            """
        )
        conn.commit()
        conn.close()

    @staticmethod
    def _add_months(value: datetime, months: int) -> datetime:
        month_index = value.month - 1 + int(months)
        year = value.year + month_index // 12
        month = month_index % 12 + 1
        day = min(value.day, calendar.monthrange(year, month)[1])
        return value.replace(year=year, month=month, day=day)

    def _record_carne_receivables(
        self,
        *,
        sale_id: int,
        customer_id: int | None,
        customer_name: str,
        total: float,
        installments: int,
        created_at: str,
        manager_approval: dict | None = None,
    ):
        self._ensure_financial_receivables_table()
        installments = max(1, int(installments or 1))
        total = round(float(total or 0.0), 2)
        base_amount = round(total / installments, 2)
        created_dt = datetime.fromisoformat(created_at)
        approval = manager_approval or {}
        approval_reason = str(approval.get("reason") or "").strip()
        manager_id = str(approval.get("manager_id") or "").strip() or None
        manager_name = str(approval.get("manager_name") or "").strip() or None
        approved_at = str(approval.get("approved_at") or "").strip() or None

        conn = sqlite3.connect(self._db_path)
        try:
            for idx in range(1, installments + 1):
                amount = base_amount if idx < installments else round(total - base_amount * (installments - 1), 2)
                due_date = self._add_months(created_dt, idx).date().isoformat()
                notes = f"Carnê venda #{sale_id}"
                if manager_id:
                    notes += f" | Aprovado por gerente {approval.get('manager_code') or ('#' + manager_id)}"
                    if manager_name:
                        notes += f" {manager_name}"
                    if approval_reason:
                        notes += f" | {approval_reason}"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO financial_receivables (
                        sale_id, customer_id, customer_name, installment_no, installment_count,
                        due_date, amount, remaining_amount, status, payment_method, notes, created_at,
                        approved_by_manager_id, approved_by_manager_name, approval_reason, approved_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', 'carne', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(sale_id),
                        int(customer_id) if customer_id is not None else None,
                        customer_name or "Consumidor Final",
                        idx,
                        installments,
                        due_date,
                        amount,
                        amount,
                        notes,
                        created_at,
                        manager_id,
                        manager_name,
                        approval_reason or None,
                        approved_at,
                    ),
                )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _money(value) -> str:
        return f"R$ {float(value or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @staticmethod
    def _format_datetime(value: str | None) -> str:
        try:
            return datetime.fromisoformat(str(value)).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return str(value or "")

    @staticmethod
    def _employee_role_label(person_type: str, employee_role: str = "", is_manager=False) -> str:
        if (person_type or "").strip() != "Funcionário":
            return ""
        role = (employee_role or "").strip()
        if role in ("Caixa", "Gerente"):
            return role
        return "Gerente" if str(is_manager) in ("1", "True", "true") else "Caixa"

    @classmethod
    def _person_code(cls, person_id, person_type: str, employee_role: str = "", is_manager=False) -> str:
        try:
            numeric_id = int(person_id)
        except (TypeError, ValueError):
            numeric_id = 0
        person_type = (person_type or "").strip()
        if person_type == "Cliente":
            prefix = "CLI"
        elif person_type == "Fornecedor":
            prefix = "FOR"
        elif person_type == "Prestador de Serviço":
            prefix = "PRE"
        elif person_type == "Funcionário":
            prefix = "GER" if cls._employee_role_label(person_type, employee_role, is_manager) == "Gerente" else "CXA"
        elif person_type == "Revendedora":
            prefix = "REV"
        else:
            prefix = "PES"
        return f"{prefix}-{numeric_id:06d}"

    @staticmethod
    def _name_from_combo_label(label: str) -> str:
        text = (label or "").strip()
        if " (" in text and text.endswith(")"):
            return text.rsplit(" (", 1)[0].strip()
        return text

    @staticmethod
    def _parse_due_date(raw) -> date | None:
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        text = str(raw or "").strip()
        if not text:
            return None
        for parser in (
            lambda value: date.fromisoformat(value[:10]),
            lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")).date(),
            lambda value: datetime.strptime(value[:10], "%d/%m/%Y").date(),
        ):
            try:
                return parser(text)
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _is_paid_status(status: str | None) -> bool:
        return (status or "").strip().lower() in {
            "paid",
            "paga",
            "pago",
            "recebida",
            "recebido",
            "received",
            "baixada",
            "baixado",
            "quitada",
            "quitado",
            "liquidada",
            "liquidado",
        }

    @staticmethod
    def _is_canceled_status(status: str | None) -> bool:
        return (status or "").strip().lower() in {
            "canceled",
            "cancelada",
            "cancelado",
        }

    def _customer_credit_limit(self, customer_id: int | None) -> float:
        if customer_id is None:
            return 0.0
        self._ensure_customer_purchase_table()
        conn = sqlite3.connect(self._db_path)
        try:
            row = conn.execute("SELECT COALESCE(credit_limit, 0) FROM people WHERE id = ?", (int(customer_id),)).fetchone()
            return float(row[0] or 0.0) if row else 0.0
        finally:
            conn.close()

    def _customer_active_credits(self, customer_id: int | None, customer_name: str = "") -> list[dict]:
        self._ensure_customer_purchase_table()
        name = (customer_name or "").strip()
        if customer_id is None and not name:
            return []
        clauses = []
        params: list = []
        if customer_id is not None:
            clauses.append("customer_id = ?")
            params.append(int(customer_id))
        if name and name != "Consumidor Final":
            clauses.append("(customer_id IS NULL AND LOWER(TRIM(COALESCE(customer_name, ''))) = LOWER(TRIM(?)))")
            params.append(name)
        if not clauses:
            return []

        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                f"""
                SELECT id, code, kind, customer_id, customer_name, balance, status
                  FROM customer_credits
                 WHERE status = 'active'
                   AND COALESCE(balance, 0) > 0
                   AND ({' OR '.join(clauses)})
                 ORDER BY created_at DESC, id DESC
                """,
                params,
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": int(row[0]),
                "code": row[1],
                "kind": row[2],
                "customer_id": row[3],
                "customer_name": row[4] or "",
                "balance": float(row[5] or 0.0),
                "status": row[6] or "active",
            }
            for row in rows
        ]

    def _customer_receivable_summary(self, customer_id: int | None, customer_name: str = "") -> dict:
        self._ensure_financial_receivables_table()
        name = (customer_name or "").strip()
        if customer_id is None and not name:
            return {"open_amount": 0.0, "overdue_amount": 0.0, "open_count": 0, "overdue_count": 0}

        clauses = []
        params: list = []
        if customer_id is not None:
            clauses.append("customer_id = ?")
            params.append(int(customer_id))
        if name and name != "Consumidor Final":
            clauses.append("(customer_id IS NULL AND LOWER(TRIM(COALESCE(customer_name, ''))) = LOWER(TRIM(?)))")
            params.append(name)
        if not clauses:
            return {"open_amount": 0.0, "overdue_amount": 0.0, "open_count": 0, "overdue_count": 0}

        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                f"""
                SELECT due_date, amount, COALESCE(remaining_amount, amount), status
                  FROM financial_receivables
                 WHERE ({' OR '.join(clauses)})
                """,
                params,
            ).fetchall()
        finally:
            conn.close()

        today = date.today()
        open_amount = overdue_amount = 0.0
        open_count = overdue_count = 0
        for due_raw, amount_raw, remaining_raw, status in rows:
            if self._is_paid_status(status) or self._is_canceled_status(status):
                continue
            amount = float(remaining_raw if remaining_raw is not None else (amount_raw or 0.0))
            if amount <= 0:
                continue
            open_amount += amount
            open_count += 1
            due_date = self._parse_due_date(due_raw)
            if due_date and due_date < today:
                overdue_amount += amount
                overdue_count += 1
        return {
            "open_amount": open_amount,
            "overdue_amount": overdue_amount,
            "open_count": open_count,
            "overdue_count": overdue_count,
        }

    def _customer_financial_summary(self, customer_id: int | None, customer_name: str = "") -> dict:
        credits = self._customer_active_credits(customer_id, customer_name)
        debts = self._customer_receivable_summary(customer_id, customer_name)
        credit_limit = self._customer_credit_limit(customer_id)
        open_amount = float(debts.get("open_amount", 0.0) or 0.0)
        return {
            "credits": credits,
            "credit_amount": sum(float(c.get("balance", 0.0) or 0.0) for c in credits),
            "credit_limit": credit_limit,
            "open_amount": open_amount,
            "overdue_amount": float(debts.get("overdue_amount", 0.0) or 0.0),
            "open_count": int(debts.get("open_count", 0) or 0),
            "overdue_count": int(debts.get("overdue_count", 0) or 0),
            "available_limit": max(0.0, credit_limit - open_amount),
        }

    def _manager_by_id(self, manager_id: str) -> dict | None:
        value = (manager_id or "").strip().upper()
        if not value:
            return None
        digits = "".join(ch for ch in value if ch.isdigit())
        if not digits:
            return None
        manager_id_int = int(digits)

        self._ensure_customer_purchase_table()
        conn = sqlite3.connect(self._db_path)
        try:
            row = conn.execute(
                """
                SELECT id, name, employee_role, is_manager
                  FROM people
                 WHERE id = ?
                   AND person_type = 'Funcionário'
                   AND (
                        COALESCE(employee_role, '') = 'Gerente'
                        OR COALESCE(is_manager, 0) = 1
                   )
                """,
                (manager_id_int,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        manager_code = self._person_code(row[0], "Funcionário", row[2], row[3])
        return {"manager_id": str(row[0]), "manager_code": manager_code, "manager_name": row[1] or ""}

    def _request_manager_approval(self, title: str, reason: str) -> dict | None:
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        lay = QFormLayout(dlg)
        lbl_reason = QLabel(reason)
        lbl_reason.setWordWrap(True)
        inp_manager = QLineEdit()
        inp_manager.setPlaceholderText("ID ou código do gerente. Ex.: GER-000001")
        lay.addRow("Motivo:", lbl_reason)
        lay.addRow("Gerente:", inp_manager)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)

        while True:
            if dlg.exec() != QDialog.Accepted:
                return None

            manager = self._manager_by_id(inp_manager.text())
            if manager:
                manager["reason"] = reason
                manager["approved_at"] = datetime.now().isoformat()
                return manager

            QMessageBox.warning(self, "Aprovação", "ID/código informado não pertence a um gerente cadastrado.")
            inp_manager.selectAll()
            inp_manager.setFocus()

    def _validate_carne_policy(self, customer_id: int | None, customer_name: str, sale_total: float) -> dict | None:
        if customer_id is None:
            QMessageBox.warning(self, "Carnê", "Selecione ou cadastre um cliente antes de finalizar venda no carnê.")
            self.cmb_customer.setFocus()
            return None

        summary = self._customer_financial_summary(customer_id, customer_name)
        projected_open = float(summary["open_amount"]) + float(sale_total or 0.0)
        reasons: list[str] = []

        if int(summary["overdue_count"]) > 0:
            reasons.append(
                f"cliente possui {summary['overdue_count']} título(s) vencido(s), total {self._money(summary['overdue_amount'])}"
            )

        if float(summary["credit_limit"]) <= 0.0:
            reasons.append("cliente sem limite de carnê definido")
        elif projected_open > float(summary["credit_limit"]) + 0.004:
            reasons.append(
                "limite excedido: "
                f"limite {self._money(summary['credit_limit'])}, "
                f"em aberto {self._money(summary['open_amount'])}, "
                f"nova venda {self._money(sale_total)}, "
                f"projetado {self._money(projected_open)}"
            )

        if not reasons:
            return {"required": False}

        reason = "; ".join(reasons)
        approval = self._request_manager_approval("Aprovação de carnê", reason)
        if not approval:
            return None
        approval["required"] = True
        return approval

    def _refresh_customer_financial_summary(self):
        customer_id, customer_name = self._selected_customer_from_combo()
        if customer_id is None:
            self.lbl_customer_financial.setText("Situação do cliente: Consumidor Final")
            if not self._selected_credit:
                self.lbl_credit_selected.setText("Vale crédito: nenhum")
            return

        summary = self._customer_financial_summary(customer_id, customer_name)
        limit_text = self._money(summary["credit_limit"]) if summary["credit_limit"] > 0 else "não definido"
        available_text = self._money(summary["available_limit"]) if summary["credit_limit"] > 0 else "sem limite disponível"
        debt_text = f"aberto {self._money(summary['open_amount'])} ({summary['open_count']} título(s))"
        overdue_text = f" | vencido {self._money(summary['overdue_amount'])} ({summary['overdue_count']})" if summary["overdue_count"] else ""
        self.lbl_customer_financial.setText(
            f"Situação do cliente: limite carnê {limit_text} | disponível {available_text} | {debt_text}{overdue_text}"
        )

        if not self._selected_credit:
            credits = summary["credits"]
            if credits:
                codes = ", ".join(f"{c['code']} ({self._money(c['balance'])})" for c in credits[:3])
                extra = f" +{len(credits) - 3}" if len(credits) > 3 else ""
                self.lbl_credit_selected.setText(
                    f"Créditos disponíveis: {self._money(summary['credit_amount'])} | {codes}{extra}"
                )
            else:
                self.lbl_credit_selected.setText("Vale crédito: nenhum")

    def reload_customers(self, selected_customer_id: int | None = None):
        previous_customer_id = selected_customer_id if selected_customer_id is not None else self.current_customer_id
        self.cmb_customer.blockSignals(True)
        self.cmb_customer.clear()
        self.cmb_customer.addItem("Consumidor Final", None)
        try:
            self._ensure_customer_purchase_table()
            conn = sqlite3.connect(self._db_path)
            rows = conn.execute(
                """
                SELECT id, name, person_type, employee_role, is_manager
                  FROM people
                 WHERE person_type IN ('Cliente', 'Revendedora')
                 ORDER BY CASE WHEN person_type = 'Cliente' THEN 0 ELSE 1 END, name ASC
                """
            ).fetchall()
            conn.close()
            for cid, name, person_type, employee_role, is_manager in rows:
                self.cmb_customer.addItem(
                    f"{name} ({self._person_code(cid, person_type, employee_role, is_manager)})",
                    int(cid),
                )
        except Exception:
            pass
        if previous_customer_id is not None:
            idx = self.cmb_customer.findData(int(previous_customer_id))
            if idx >= 0:
                self.cmb_customer.setCurrentIndex(idx)
        self.cmb_customer.blockSignals(False)
        self.on_customer_changed()

    def on_customer_changed(self):
        new_customer_id = self.cmb_customer.currentData()
        if self._selected_credit and new_customer_id != self.current_customer_id:
            self._selected_credit = None
        self.current_customer_id = new_customer_id
        self.lbl_customer_selected.setText(f"Cliente da venda: {self.cmb_customer.currentText()}")
        if self._sale_channel_code() == "delivery" and not (self.ed_delivery_phone.text() or "").strip():
            details = self._customer_details(new_customer_id)
            if details.get("phone"):
                self.ed_delivery_phone.setText(details["phone"])
        self._refresh_customer_financial_summary()

    def _sale_channel_code(self) -> str:
        label = self.cmb_sale_type.currentText() if hasattr(self, "cmb_sale_type") else "Balcão"
        mapping = {"Balcão": "counter", "Delivery": "delivery", "Retirada": "pickup"}
        return mapping.get(label, "counter")

    def _delivery_freight_value(self) -> float:
        if self._sale_channel_code() != "delivery":
            return 0.0
        return float(self.sp_delivery_freight.value()) if hasattr(self, "sp_delivery_freight") else 0.0

    def on_sale_type_changed(self, *_args):
        is_delivery = self._sale_channel_code() == "delivery"
        if hasattr(self, "delivery_widget"):
            self.delivery_widget.setVisible(is_delivery)
        if is_delivery and self.current_customer_id is not None and not (self.ed_delivery_phone.text() or "").strip():
            details = self._customer_details(self.current_customer_id)
            if details.get("phone"):
                self.ed_delivery_phone.setText(details["phone"])
        self.update_totals()

    def _on_people_changed(self, payload=None):
        payload = payload or {}
        target_customer_id = self.current_customer_id
        if (
            isinstance(payload, dict)
            and payload.get("action") != "deleted"
            and (payload.get("person_type") or "").strip() == "Cliente"
            and payload.get("id") is not None
        ):
            target_customer_id = int(payload["id"])
        self.reload_customers(selected_customer_id=target_customer_id)

    def open_customers_window(self):
        self.customers_win = CustomersWindow(self.client.base_url, bus=self.bus)
        if not self.bus:
            self.customers_win.people_changed.connect(self._on_people_changed)
        self.customers_win.show()

    def open_consignment_pdv_dialog(self):
        self._ensure_customer_purchase_table()
        self._ensure_consignment_schema()

        dlg = QDialog(self)
        dlg.setWindowTitle("PDV - Consignação")
        dlg.resize(980, 620)
        root = QVBoxLayout(dlg)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        page_open = QWidget()
        open_layout = QVBoxLayout(page_open)
        row_filter = QHBoxLayout()
        cmb_reseller = QComboBox()
        cmb_reseller.addItem("Todas as revendedoras", None)
        for reseller in self._list_resellers():
            cmb_reseller.addItem(
                f"{reseller['name']} ({self._person_code(reseller['id'], 'Revendedora')})",
                int(reseller["id"]),
            )
        row_filter.addWidget(QLabel("Revendedora:"))
        row_filter.addWidget(cmb_reseller, 1)
        open_layout.addLayout(row_filter)

        table = QTableWidget(0, 8)
        table.setHorizontalHeaderLabels(["ID", "Revendedora", "Produto", "SKU", "Grade", "Qtd", "Valor", "Data"])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for col in range(3, table.columnCount()):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        open_layout.addWidget(table, 1)
        tabs.addTab(page_open, "Em consignação")

        page_sold = QWidget()
        sold_form = QFormLayout(page_sold)
        lbl_selected_sold = QLabel("Selecione uma consignação na primeira aba.")
        inp_customer_name = QLineEdit()
        inp_customer_name.setPlaceholderText("Nome da cliente final")
        inp_customer_phone = QLineEdit()
        inp_customer_phone.setPlaceholderText("Telefone")
        btn_sold = QPushButton("Confirmar: vendeu")
        sold_form.addRow(lbl_selected_sold)
        sold_form.addRow("Cliente:", inp_customer_name)
        sold_form.addRow("Telefone:", inp_customer_phone)
        sold_form.addRow(btn_sold)
        tabs.addTab(page_sold, "Vendeu")

        page_return = QWidget()
        return_form = QFormLayout(page_return)
        lbl_selected_return = QLabel("Selecione uma consignação na primeira aba.")
        btn_return = QPushButton("Confirmar: não vendeu / voltar ao estoque")
        return_form.addRow(lbl_selected_return)
        return_form.addRow(btn_return)
        tabs.addTab(page_return, "Não vendeu")

        footer = QHBoxLayout()
        btn_refresh = QPushButton("Atualizar")
        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(dlg.accept)
        footer.addWidget(btn_refresh)
        footer.addStretch(1)
        footer.addWidget(btn_close)
        root.addLayout(footer)

        selected_cache: dict[str, dict | None] = {"value": None}

        current_customer_id = self.cmb_customer.currentData()
        if current_customer_id is not None:
            conn = sqlite3.connect(self._db_path)
            try:
                row = conn.execute(
                    "SELECT person_type FROM people WHERE id = ?",
                    (int(current_customer_id),),
                ).fetchone()
                if row and row[0] == "Revendedora":
                    idx = cmb_reseller.findData(int(current_customer_id))
                    if idx >= 0:
                        cmb_reseller.setCurrentIndex(idx)
            finally:
                conn.close()

        def selected_consignment() -> dict | None:
            row_idx = table.currentRow()
            if row_idx < 0:
                return None
            try:
                consignment_id = int(table.item(row_idx, 0).text())
            except Exception:
                return None
            return self._get_open_consignment(consignment_id)

        def sync_selected():
            item = selected_consignment()
            selected_cache["value"] = item
            if not item:
                text = "Selecione uma consignação na primeira aba."
            else:
                text = (
                    f"#{item['id']} | {item['reseller_name']} | "
                    f"{item['product_name']} | qtd {item['qty']} | {self._money(item['qty'] * item['unit_price'])}"
                )
            lbl_selected_sold.setText(text)
            lbl_selected_return.setText(text)

        def render():
            reseller_id = cmb_reseller.currentData()
            rows = self._list_open_consignments(reseller_id)
            table.setRowCount(0)
            for item in rows:
                row = table.rowCount()
                table.insertRow(row)
                values = [
                    item["id"],
                    item["reseller_name"],
                    item["product_name"],
                    item["product_sku"],
                    item["grade"],
                    item["qty"],
                    self._money(item["qty"] * item["unit_price"]),
                    self._format_datetime(item["created_at"]),
                ]
                for col, value in enumerate(values):
                    cell = QTableWidgetItem(str(value or ""))
                    if col in (0, 5):
                        cell.setTextAlignment(Qt.AlignCenter)
                    if col == 6:
                        cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    table.setItem(row, col, cell)
            table.resizeRowsToContents()
            if table.rowCount() > 0:
                table.selectRow(0)
            sync_selected()

        def confirm_sold():
            item = selected_cache.get("value") or selected_consignment()
            if not item:
                QMessageBox.warning(dlg, "Consignação", "Selecione uma consignação em aberto.")
                tabs.setCurrentIndex(0)
                return
            name = inp_customer_name.text().strip()
            phone = inp_customer_phone.text().strip()
            if not name:
                QMessageBox.warning(dlg, "Cliente final", "Informe o nome da cliente.")
                inp_customer_name.setFocus()
                return
            try:
                customer_id = self._find_or_create_customer(name, phone)
                self._close_consignment_as_sold(item, customer_id, name, phone)
                self._record_consignment_customer_purchase(item, customer_id, name)
                self.reload_customers(selected_customer_id=customer_id)
                inp_customer_name.clear()
                inp_customer_phone.clear()
                render()
                QMessageBox.information(dlg, "Consignação", "Consignação marcada como vendida. Cliente final registrado.")
            except Exception as e:
                QMessageBox.critical(dlg, "Erro", self._friendly_error(e))

        def confirm_return():
            item = selected_cache.get("value") or selected_consignment()
            if not item:
                QMessageBox.warning(dlg, "Consignação", "Selecione uma consignação em aberto.")
                tabs.setCurrentIndex(0)
                return
            if QMessageBox.question(
                dlg,
                "Não vendeu",
                f"Voltar {item['qty']} item(ns) de {item['product_name']} ao estoque?",
            ) != QMessageBox.Yes:
                return
            try:
                grade = item.get("grade") or ""
                grade_label = f" [{grade}]" if grade else ""
                reason = f"DEVOLUÇÃO CONSIGNAÇÃO REV-{int(item['reseller_id']):06d} - {item['reseller_name']}{grade_label}"
                self.client.adjust_stock(int(item["product_id"]), int(item["qty"]), reason, grade=grade or None)
                self._close_consignment_as_returned(item["id"])
                self.reload_products()
                if self.bus and hasattr(self.bus, "emit"):
                    self.bus.emit("stock_changed")
                    self.bus.emit("products_changed")
                render()
                QMessageBox.information(dlg, "Consignação", "Produto devolvido ao estoque.")
            except Exception as e:
                QMessageBox.critical(dlg, "Erro", self._friendly_error(e))

        cmb_reseller.currentIndexChanged.connect(render)
        table.itemSelectionChanged.connect(sync_selected)
        btn_refresh.clicked.connect(render)
        btn_sold.clicked.connect(confirm_sold)
        btn_return.clicked.connect(confirm_return)
        render()
        dlg.exec()

    def _list_resellers(self) -> list[dict]:
        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT id, name FROM people WHERE person_type = 'Revendedora' ORDER BY name ASC"
            ).fetchall()
            return [{"id": int(row[0]), "name": row[1] or ""} for row in rows]
        finally:
            conn.close()

    def _list_open_consignments(self, reseller_id: int | None = None) -> list[dict]:
        sql = """
            SELECT id, reseller_id, reseller_name, product_id, product_name, product_sku,
                   grade, qty, unit_price, created_at
              FROM reseller_consignments
             WHERE status = 'Em consignação'
        """
        params: list = []
        if reseller_id is not None:
            sql += " AND reseller_id = ?"
            params.append(int(reseller_id))
        sql += " ORDER BY created_at DESC, id DESC"
        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [self._consignment_row_to_dict(row) for row in rows]
        finally:
            conn.close()

    def _get_open_consignment(self, consignment_id: int) -> dict | None:
        conn = sqlite3.connect(self._db_path)
        try:
            row = conn.execute(
                """
                SELECT id, reseller_id, reseller_name, product_id, product_name, product_sku,
                       grade, qty, unit_price, created_at
                  FROM reseller_consignments
                 WHERE id = ? AND status = 'Em consignação'
                """,
                (int(consignment_id),),
            ).fetchone()
            return self._consignment_row_to_dict(row) if row else None
        finally:
            conn.close()

    @staticmethod
    def _consignment_row_to_dict(row) -> dict:
        return {
            "id": int(row[0]),
            "reseller_id": int(row[1]),
            "reseller_name": row[2] or "",
            "product_id": int(row[3]),
            "product_name": row[4] or "",
            "product_sku": row[5] or "",
            "grade": row[6] or "",
            "qty": int(row[7] or 0),
            "unit_price": float(row[8] or 0.0),
            "created_at": row[9] or "",
        }

    def _find_or_create_customer(self, name: str, phone: str = "") -> int:
        conn = sqlite3.connect(self._db_path)
        try:
            row = None
            if phone:
                row = conn.execute(
                    "SELECT id FROM people WHERE person_type = 'Cliente' AND TRIM(COALESCE(phone, '')) = ? LIMIT 1",
                    (phone.strip(),),
                ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT id FROM people WHERE person_type = 'Cliente' AND LOWER(TRIM(name)) = LOWER(TRIM(?)) LIMIT 1",
                    (name.strip(),),
                ).fetchone()
            if row:
                return int(row[0])
            cur = conn.execute(
                """
                INSERT INTO people (person_type, name, phone, email, document, credit_limit, employee_role, is_manager)
                VALUES ('Cliente', ?, ?, '', '', 0, '', 0)
                """,
                (name.strip(), phone.strip()),
            )
            conn.commit()
            customer_id = int(cur.lastrowid)
            if self.bus and hasattr(self.bus, "emit"):
                payload = {"action": "created", "id": customer_id, "person_type": "Cliente"}
                self.bus.emit("people_changed", payload)
                self.bus.emit("customers_changed", payload)
            return customer_id
        finally:
            conn.close()

    def _close_consignment_as_sold(self, item: dict, customer_id: int, customer_name: str, customer_phone: str):
        now = datetime.now().isoformat()
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute(
                """
                UPDATE reseller_consignments
                   SET status = 'Vendido',
                       closed_at = ?,
                       sold_at = ?,
                       final_customer_id = ?,
                       final_customer_name = ?,
                       final_customer_phone = ?
                 WHERE id = ? AND status = 'Em consignação'
                """,
                (
                    now,
                    now,
                    int(customer_id),
                    customer_name.strip(),
                    customer_phone.strip(),
                    int(item["id"]),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _close_consignment_as_returned(self, consignment_id: int):
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute(
                """
                UPDATE reseller_consignments
                   SET status = 'Devolvido',
                       closed_at = ?
                 WHERE id = ? AND status = 'Em consignação'
                """,
                (datetime.now().isoformat(), int(consignment_id)),
            )
            conn.commit()
        finally:
            conn.close()

    def _record_consignment_customer_purchase(self, item: dict, customer_id: int, customer_name: str):
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute(
                """
                INSERT INTO customer_purchases
                    (sale_id, customer_id, customer_name, product_id, product_name, qty, total_value, purchased_at)
                VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(customer_id),
                    customer_name,
                    int(item["product_id"]),
                    item["product_name"],
                    int(item["qty"]),
                    float(item["unit_price"]) * int(item["qty"]),
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _load_open_cash_session(self):
        conn = sqlite3.connect(self._db_path)
        row = conn.execute(
            "SELECT id FROM cash_sessions WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.close()
        self.current_cash_session_id = int(row[0]) if row else None
        self._refresh_cash_session_label()

    def _get_current_session(self):
        if not self.current_cash_session_id:
            return None
        conn = sqlite3.connect(self._db_path)
        row = conn.execute(
            "SELECT id, opened_at, opened_by, opening_cash, cash_sales_total FROM cash_sessions WHERE id = ?",
            (self.current_cash_session_id,),
        ).fetchone()
        conn.close()
        return row

    def _cash_session_operator_name(self, opened_by: str | None) -> str:
        session_operator = str(getattr(current_session, "user_name", "") or "").strip()
        return (opened_by or session_operator or "Nao informado").strip()

    def _refresh_cash_session_label(self):
        if not hasattr(self, "lbl_cash_session"):
            return
        sess = self._get_current_session()
        if not sess:
            self.lbl_cash_session.setText("Caixa: fechado")
            self.lbl_cash_session.setStyleSheet("color:#f97316; font-weight:700;")
            return
        session_id, opened_at, opened_by, opening_cash, _cash_sales_total = sess
        operator_name = self._cash_session_operator_name(opened_by)
        opened_label = ""
        try:
            opened_label = datetime.fromisoformat(opened_at).strftime("%d/%m/%Y %H:%M")
        except Exception:
            opened_label = str(opened_at or "").strip()
        details = f"Caixa #{session_id} aberto por: {operator_name}"
        if opened_label:
            details += f" desde {opened_label}"
        details += f" | Saldo inicial: R$ {float(opening_cash or 0):,.2f}"
        self.lbl_cash_session.setText(details)
        self.lbl_cash_session.setStyleSheet("color:#22c55e; font-weight:700;")

    def _customer_details(self, customer_id) -> dict:
        if customer_id is None:
            return {}
        try:
            conn = sqlite3.connect(self._db_path)
            row = conn.execute(
                "SELECT name, phone, document FROM people WHERE id = ?",
                (int(customer_id),),
            ).fetchone()
            conn.close()
            if not row:
                return {}
            return {
                "name": row[0] or "",
                "phone": row[1] or "",
                "document": row[2] or "",
            }
        except Exception:
            return {}

    def _selected_customer_from_combo(self) -> tuple[int | None, str]:
        customer_id = self.cmb_customer.currentData()
        customer_label = self.cmb_customer.currentText()
        customer_name = self._name_from_combo_label(customer_label) if customer_label else "Consumidor Final"
        return customer_id, customer_name or "Consumidor Final"

    def _delivery_form_values(self, *, validate: bool = False) -> dict | None:
        if self._sale_channel_code() != "delivery":
            return None

        customer_id, customer_name = self._selected_customer_from_combo()
        phone = (self.ed_delivery_phone.text() or "").strip()
        address = (self.ed_delivery_address.text() or "").strip()
        reference = (self.ed_delivery_reference.text() or "").strip()
        carrier = (self.ed_delivery_carrier.text() or "").strip()
        notes = (self.ed_delivery_notes.text() or "").strip()
        freight = float(self.sp_delivery_freight.value())
        packages = max(1, int(self.sp_delivery_packages.value()))

        if validate:
            if customer_id is None:
                QMessageBox.warning(self, "Delivery", "Selecione ou cadastre o cliente antes de finalizar delivery.")
                self.cmb_customer.setFocus()
                return None
            if not address:
                QMessageBox.warning(self, "Delivery", "Informe o endereço de entrega.")
                self.ed_delivery_address.setFocus()
                return None
            if not carrier:
                QMessageBox.warning(self, "Delivery", "Informe o transportador/entregador.")
                self.ed_delivery_carrier.setFocus()
                return None

        return {
            "customer_id": customer_id,
            "customer_name": customer_name,
            "customer_phone": phone,
            "delivery_address": address,
            "delivery_reference": reference,
            "carrier": carrier,
            "freight_value": freight,
            "package_count": packages,
            "notes": notes,
        }

    def _record_delivery_order(
        self,
        *,
        sale_id: int,
        customer_id: int | None,
        customer_name: str,
        created_at: str,
        delivery_data: dict,
    ) -> dict:
        ensure_delivery_schema(self._db_path)
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            existing = conn.execute(
                "SELECT id FROM delivery_orders WHERE sale_id = ?",
                (int(sale_id),),
            ).fetchone()
            values = (
                int(sale_id),
                f"VENDA-{int(sale_id)}",
                int(customer_id) if customer_id is not None else None,
                customer_name or delivery_data.get("customer_name") or "Cliente",
                delivery_data.get("customer_phone") or "",
                delivery_data.get("delivery_address") or "",
                delivery_data.get("delivery_reference") or "",
                delivery_data.get("carrier") or "",
                float(delivery_data.get("freight_value") or 0.0),
                max(1, int(delivery_data.get("package_count") or 1)),
                delivery_data.get("notes") or "",
                created_at,
                datetime.now().isoformat(),
            )
            if existing:
                delivery_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE delivery_orders
                       SET sale_code = ?, customer_id = ?, customer_name = ?, customer_phone = ?,
                           delivery_address = ?, delivery_reference = ?, carrier = ?, freight_value = ?,
                           package_count = ?, notes = ?, updated_at = ?
                     WHERE id = ?
                    """,
                    (
                        values[1],
                        values[2],
                        values[3],
                        values[4],
                        values[5],
                        values[6],
                        values[7],
                        values[8],
                        values[9],
                        values[10],
                        values[12],
                        delivery_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO delivery_orders (
                        sale_id, sale_code, customer_id, customer_name, customer_phone,
                        delivery_address, delivery_reference, carrier, freight_value,
                        package_count, notes, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                delivery_id = int(cur.lastrowid)
            tracking = delivery_code(delivery_id)
            conn.execute(
                "UPDATE delivery_orders SET tracking_code = ? WHERE id = ? AND (tracking_code IS NULL OR tracking_code = '')",
                (tracking, delivery_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM delivery_orders WHERE id = ?", (delivery_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def _delivery_label_text(self, data: dict) -> str:
        width = COUPON_COLUMNS

        def line(char="-"):
            return char * width

        rows = [
            "ETIQUETA DE DELIVERY".center(width),
            line(),
            f"Entrega: {delivery_code(data.get('id'))}",
            f"Venda: {data.get('sale_code') or ('VENDA-' + str(data.get('sale_id')))}",
            f"Cliente: {data.get('customer_name') or '-'}",
            f"Telefone: {data.get('customer_phone') or '-'}",
            line(),
            "ENDERECO:",
            str(data.get("delivery_address") or "-"),
        ]
        if data.get("delivery_reference"):
            rows.append(f"Ref.: {data.get('delivery_reference')}")
        rows.extend(
            [
                line(),
                f"Transportador: {data.get('carrier') or '-'}",
                f"Frete: {self._money(data.get('freight_value'))}",
                f"Volumes: {int(data.get('package_count') or 1)}",
                f"Rastreio: {data.get('tracking_code') or delivery_code(data.get('id'))}",
            ]
        )
        if data.get("notes"):
            rows.extend([line(), f"Obs.: {data.get('notes')}"])
        rows.append(line())
        return "\n".join(rows) + "\n"

    def _delivery_qr_payload(self, data: dict) -> str:
        return (
            f"ENTREGA:{delivery_code(data.get('id'))}|"
            f"VENDA:{data.get('sale_id')}|"
            f"CLIENTE:{data.get('customer_name') or ''}"
        )[:100]

    @staticmethod
    def _payment_label_from_code(payment_method: str | None) -> str:
        mapping = {
            "cash": "Dinheiro",
            "pix": "Pix",
            "card": "Cartao",
            "carne": "Carne",
            "credit": "Vale Credito",
            "gift_card": "Vale Presente",
        }
        return mapping.get((payment_method or "").strip().lower(), payment_method or "Dinheiro")

    def _resolve_credit_customer(self, credit: dict, *, update_combo: bool = False) -> tuple[int | None, str]:
        credit_customer_id = credit.get("customer_id")
        credit_customer_name = (credit.get("customer_name") or "").strip()

        if credit_customer_id is not None:
            idx = self.cmb_customer.findData(int(credit_customer_id))
            if idx < 0:
                self.reload_customers()
                idx = self.cmb_customer.findData(int(credit_customer_id))
            if idx < 0:
                raise ValueError(f"Cliente do vale {self._person_code(credit_customer_id, 'Cliente')} não encontrado no cadastro.")
            if update_combo:
                self.cmb_customer.setCurrentIndex(idx)
            combo_name = self._name_from_combo_label(self.cmb_customer.itemText(idx))
            resolved_name = credit_customer_name or combo_name
            if update_combo:
                self.lbl_customer_selected.setText(f"Cliente da venda: {resolved_name}")
            return int(credit_customer_id), resolved_name

        if credit_customer_name and credit_customer_name.lower() not in ("consumidor final", "sem cliente definido"):
            for idx in range(self.cmb_customer.count()):
                item_customer_id = self.cmb_customer.itemData(idx)
                item_name = self._name_from_combo_label(self.cmb_customer.itemText(idx))
                if item_customer_id is not None and item_name.casefold() == credit_customer_name.casefold():
                    if update_combo:
                        self.cmb_customer.setCurrentIndex(idx)
                        self.lbl_customer_selected.setText(f"Cliente da venda: {item_name}")
                    return int(item_customer_id), item_name
            if update_combo:
                self.lbl_customer_selected.setText(f"Cliente da venda: {credit_customer_name}")
            return None, credit_customer_name

        return self._selected_customer_from_combo()

    @staticmethod
    def _extract_sale_id(scanned_text: str) -> int | None:
        raw = (scanned_text or "").strip().upper()
        if not raw:
            return None
        for marker in ("VENDA-", "VENDA:", "VENDA #", "#"):
            if marker in raw:
                raw = raw.split(marker, 1)[1]
                break
        digits = "".join(ch for ch in raw if ch.isdigit())
        return int(digits) if digits else None

    def _sale_customer_from_local(self, sale_id: int) -> dict:
        try:
            conn = sqlite3.connect(self._db_path)
            row = conn.execute(
                """
                SELECT customer_id, customer_name
                  FROM customer_purchases
                 WHERE sale_id = ?
                 ORDER BY id
                 LIMIT 1
                """,
                (int(sale_id),),
            ).fetchone()
            conn.close()
            if not row:
                return {}
            return {"customer_id": row[0], "customer_name": row[1] or ""}
        except Exception:
            return {}

    def _returned_qty(self, sale_item_id: int) -> int:
        try:
            conn = sqlite3.connect(self._db_path)
            value = conn.execute(
                "SELECT COALESCE(SUM(qty), 0) FROM return_records WHERE sale_item_id = ?",
                (int(sale_item_id),),
            ).fetchone()[0]
            conn.close()
            return int(value or 0)
        except Exception:
            return 0

    def _settle_carne_return_receivables(self, sale_id: int, value: float, reason: str = "") -> dict:
        self._ensure_financial_receivables_table()
        remaining_to_settle = round(float(value or 0.0), 2)
        if remaining_to_settle <= 0:
            return {"settled_value": 0.0, "remaining_value": 0.0, "installments": []}

        now = datetime.now().isoformat()
        installments: list[dict] = []
        settled_value = 0.0

        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                """
                SELECT
                    id,
                    installment_no,
                    installment_count,
                    amount,
                    COALESCE(paid_amount, 0),
                    COALESCE(remaining_amount, amount),
                    status
                  FROM financial_receivables
                 WHERE sale_id = ?
                   AND LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                   AND LOWER(COALESCE(status, 'open')) <> 'paid'
                 ORDER BY due_date ASC, installment_no ASC, id ASC
                """,
                (int(sale_id),),
            ).fetchall()

            for receivable_id, installment_no, installment_count, amount, paid_amount, remaining_amount, status in rows:
                if remaining_to_settle <= 0.001:
                    break
                open_amount = round(float(remaining_amount if remaining_amount is not None else amount or 0.0), 2)
                if open_amount <= 0:
                    continue

                paid_value = round(min(open_amount, remaining_to_settle), 2)
                new_paid = round(float(paid_amount or 0.0) + paid_value, 2)
                new_remaining = round(max(0.0, open_amount - paid_value), 2)
                new_status = "paid" if new_remaining <= 0.001 else "partial"
                notes_suffix = f"Baixa por devolução venda #{sale_id}"
                if reason:
                    notes_suffix += f" - {reason}"

                conn.execute(
                    """
                    UPDATE financial_receivables
                       SET paid_amount = ?,
                           remaining_amount = ?,
                           status = ?,
                           paid_at = CASE WHEN ? = 'paid' THEN ? ELSE paid_at END,
                           paid_by = COALESCE(paid_by, 'devolucao'),
                           notes = TRIM(COALESCE(notes, '') || ' | ' || ?)
                     WHERE id = ?
                    """,
                    (new_paid, new_remaining, new_status, new_status, now, notes_suffix, int(receivable_id)),
                )
                installments.append(
                    {
                        "id": int(receivable_id),
                        "installment_no": int(installment_no or 1),
                        "installment_count": int(installment_count or 1),
                        "paid_value": paid_value,
                        "status": "Quitada" if new_status == "paid" else "Parcial",
                    }
                )
                settled_value = round(settled_value + paid_value, 2)
                remaining_to_settle = round(remaining_to_settle - paid_value, 2)

            remaining_value = conn.execute(
                """
                SELECT COALESCE(SUM(COALESCE(remaining_amount, amount)), 0)
                  FROM financial_receivables
                 WHERE sale_id = ?
                   AND LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                   AND LOWER(COALESCE(status, 'open')) <> 'paid'
                """,
                (int(sale_id),),
            ).fetchone()[0]
            conn.commit()
        finally:
            conn.close()

        return {
            "settled_value": float(settled_value),
            "remaining_value": float(remaining_value or 0.0),
            "installments": installments,
        }

    def _create_credit(
        self,
        value: float,
        *,
        kind: str,
        customer_id=None,
        customer_name: str = "",
        origin_sale_id=None,
        reason: str = "",
    ) -> dict:
        now = datetime.now().isoformat()
        prefix = "VP" if kind == "gift" else "VC"
        code = f"{prefix}-{datetime.now().strftime('%Y%m%d%H%M%S%f')[:-3]}"
        conn = sqlite3.connect(self._db_path)
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO customer_credits
                (code, kind, customer_id, customer_name, initial_value, balance, origin_sale_id, created_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')
            """,
            (
                code,
                kind,
                int(customer_id) if customer_id is not None else None,
                customer_name or None,
                float(value),
                float(value),
                int(origin_sale_id) if origin_sale_id is not None else None,
                now,
            ),
        )
        credit_id = int(cur.lastrowid)
        cur.execute(
            """
            INSERT INTO customer_credit_movements (credit_id, type, value, reason, sale_id, created_at)
            VALUES (?, 'create', ?, ?, ?, ?)
            """,
            (credit_id, float(value), reason, int(origin_sale_id) if origin_sale_id is not None else None, now),
        )
        conn.commit()
        conn.close()
        return {
            "id": credit_id,
            "code": code,
            "kind": kind,
            "balance": float(value),
            "customer_id": customer_id,
            "customer_name": customer_name,
            "origin_sale_id": origin_sale_id,
            "created_at": now,
        }

    def _find_credit(self, code: str) -> dict | None:
        cleaned = (code or "").strip().upper()
        if not cleaned:
            return None
        try:
            conn = sqlite3.connect(self._db_path)
            row = conn.execute(
                """
                SELECT id, code, kind, customer_id, customer_name, balance, status
                  FROM customer_credits
                 WHERE UPPER(code) = ?
                 LIMIT 1
                """,
                (cleaned,),
            ).fetchone()
            conn.close()
            if not row:
                return None
            return {
                "id": int(row[0]),
                "code": row[1],
                "kind": row[2],
                "customer_id": row[3],
                "customer_name": row[4] or "",
                "balance": float(row[5] or 0.0),
                "status": row[6] or "active",
            }
        except Exception:
            return None

    def _consume_credit(
        self,
        credit_id: int,
        value: float,
        sale_id: int,
        *,
        reason: str = "Uso no PDV",
        clear_selected: bool = True,
    ):
        now = datetime.now().isoformat()
        conn = sqlite3.connect(self._db_path)
        row = conn.execute(
            "SELECT balance FROM customer_credits WHERE id = ? AND status = 'active'",
            (int(credit_id),),
        ).fetchone()
        if not row:
            conn.close()
            raise ValueError("Vale crédito não encontrado ou inativo.")
        balance = float(row[0] or 0.0)
        if balance + 0.001 < float(value):
            conn.close()
            raise ValueError("Saldo do vale crédito insuficiente.")
        new_balance = max(0.0, balance - float(value))
        status = "used" if new_balance <= 0.001 else "active"
        conn.execute(
            "UPDATE customer_credits SET balance = ?, status = ? WHERE id = ?",
            (new_balance, status, int(credit_id)),
        )
        conn.execute(
            """
            INSERT INTO customer_credit_movements (credit_id, type, value, reason, sale_id, created_at)
            VALUES (?, 'use', ?, ?, ?, ?)
            """,
            (int(credit_id), float(value), reason, int(sale_id), now),
        )
        conn.commit()
        conn.close()
        if clear_selected:
            self._selected_credit = None
            self.lbl_credit_selected.setText("Vale crédito: nenhum")
        self._refresh_customer_financial_summary()

    def _record_cash_session_sale(self, sale_id: int | None, payment_method: str, total: float, created_at: str):
        if self.current_cash_session_id is None:
            return
        payment = (payment_method or "cash").strip().lower()
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            INSERT OR REPLACE INTO cash_session_sales
                (session_id, sale_id, payment_method, total, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                int(self.current_cash_session_id),
                int(sale_id) if sale_id is not None else None,
                payment,
                float(total or 0.0),
                created_at,
            ),
        )
        cash_total = conn.execute(
            """
            SELECT COALESCE(SUM(total), 0)
              FROM cash_session_sales
             WHERE session_id = ?
               AND payment_method = 'cash'
            """,
            (int(self.current_cash_session_id),),
        ).fetchone()[0]
        conn.execute(
            "UPDATE cash_sessions SET cash_sales_total = ? WHERE id = ?",
            (float(cash_total or 0.0), int(self.current_cash_session_id)),
        )
        conn.commit()
        conn.close()

    def _session_sales_totals(self, session_id: int, fallback_cash_total: float = 0.0) -> dict[str, float]:
        totals = {"cash": 0.0, "pix": 0.0, "card": 0.0, "carne": 0.0, "credit": 0.0, "gift_card": 0.0}
        try:
            conn = sqlite3.connect(self._db_path)
            rows = conn.execute(
                """
                SELECT payment_method, COALESCE(SUM(total), 0)
                  FROM cash_session_sales
                 WHERE session_id = ?
                 GROUP BY payment_method
                """,
                (int(session_id),),
            ).fetchall()
            conn.close()
            for payment, value in rows:
                key = (payment or "cash").strip().lower()
                if key in totals:
                    totals[key] = float(value or 0.0)
        except Exception:
            pass
        if not any(abs(value) >= 0.01 for value in totals.values()):
            totals["cash"] = float(fallback_cash_total or 0.0)
        totals["all"] = sum(totals.get(key, 0.0) for key in ("cash", "pix", "card", "carne", "credit", "gift_card"))
        return totals

    def _session_cash_movement_totals(self, session_id: int) -> dict[str, float]:
        totals = {"entries": 0.0, "withdrawals": 0.0}
        try:
            conn = sqlite3.connect(self._db_path)
            rows = conn.execute(
                """
                SELECT LOWER(TRIM(COALESCE(type, ''))), COALESCE(SUM(value), 0)
                  FROM cash_movements
                 WHERE session_id = ?
                 GROUP BY LOWER(TRIM(COALESCE(type, '')))
                """,
                (int(session_id),),
            ).fetchall()
            conn.close()
            for movement_type, value in rows:
                key = str(movement_type or "").strip().lower()
                amount = float(value or 0.0)
                if key in {"entrada", "suprimento"}:
                    totals["entries"] += amount
                elif key in {"sangria", "saida", "saída", "retirada"}:
                    totals["withdrawals"] += amount
        except Exception:
            pass
        return totals

    def _current_operator_name(self) -> str:
        sess = self._get_current_session()
        if sess:
            return self._cash_session_operator_name(sess[2])
        return str(getattr(current_session, "user_name", "") or "").strip() or "Nao informado"

    def _day_sales_summary_for_operator(self, operator_name: str, target_date: date | None = None) -> dict:
        self._ensure_cash_tables()
        target_date = target_date or date.today()
        start = datetime.combine(target_date, datetime.min.time()).isoformat()
        end = datetime.combine(target_date, datetime.max.time()).isoformat()
        totals = {"cash": 0.0, "pix": 0.0, "card": 0.0, "carne": 0.0, "credit": 0.0, "gift_card": 0.0}
        sales: list[dict] = []
        products: list[dict] = []

        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                """
                SELECT
                    css.sale_id,
                    css.payment_method,
                    css.total,
                    css.created_at,
                    cs.id AS session_id
                  FROM cash_session_sales css
                  JOIN cash_sessions cs ON cs.id = css.session_id
                 WHERE css.created_at >= ?
                   AND css.created_at <= ?
                   AND LOWER(TRIM(COALESCE(cs.opened_by, ''))) = LOWER(TRIM(?))
                 ORDER BY css.created_at ASC, css.id ASC
                """,
                (start, end, operator_name),
            ).fetchall()

            sale_ids: list[int] = []
            for sale_id, payment_method, total, created_at, session_id in rows:
                key = (payment_method or "cash").strip().lower()
                value = float(total or 0.0)
                if key in totals:
                    totals[key] += value
                sales.append(
                    {
                        "sale_id": int(sale_id) if sale_id is not None else None,
                        "payment_method": key,
                        "total": value,
                        "created_at": created_at,
                        "session_id": int(session_id),
                    }
                )
                if sale_id is not None:
                    sale_ids.append(int(sale_id))

            if sale_ids:
                placeholders = ",".join("?" for _ in sale_ids)
                product_rows = conn.execute(
                    f"""
                    SELECT
                        COALESCE(NULLIF(TRIM(product_name), ''), 'Produto') AS product_name,
                        COALESCE(SUM(qty), 0) AS qty,
                        COALESCE(SUM(total_value), 0) AS total
                      FROM customer_purchases
                     WHERE sale_id IN ({placeholders})
                     GROUP BY LOWER(TRIM(COALESCE(product_name, 'Produto')))
                     ORDER BY qty DESC, total DESC, product_name ASC
                    """,
                    sale_ids,
                ).fetchall()
                products = [
                    {"name": row[0] or "Produto", "qty": int(row[1] or 0), "total": float(row[2] or 0.0)}
                    for row in product_rows
                ]

            movement_rows = conn.execute(
                """
                SELECT LOWER(TRIM(COALESCE(cm.type, ''))), COALESCE(SUM(cm.value), 0)
                  FROM cash_movements cm
                  JOIN cash_sessions cs ON cs.id = cm.session_id
                 WHERE cm.timestamp >= ?
                   AND cm.timestamp <= ?
                   AND LOWER(TRIM(COALESCE(cs.opened_by, ''))) = LOWER(TRIM(?))
                 GROUP BY LOWER(TRIM(COALESCE(cm.type, '')))
                """,
                (start, end, operator_name),
            ).fetchall()
            for movement_type, value in movement_rows:
                key = str(movement_type or "").strip().lower()
                amount = float(value or 0.0)
                if key in {"entrada", "suprimento"}:
                    totals["cash_entries"] = totals.get("cash_entries", 0.0) + amount
                elif key in {"sangria", "saida", "saída", "retirada"}:
                    totals["cash_withdrawals"] = totals.get("cash_withdrawals", 0.0) + amount
        finally:
            conn.close()

        totals["all"] = sum(totals.get(key, 0.0) for key in ("cash", "pix", "card", "carne", "credit", "gift_card"))
        return {
            "operator": operator_name,
            "date": target_date,
            "totals": totals,
            "sales": sales,
            "products": products,
            "sales_count": len(sales),
        }

    def print_day_sales_summary(self):
        operator_name = self._current_operator_name()
        data = self._day_sales_summary_for_operator(operator_name)
        date_label = data["date"].strftime("%d/%m/%Y")
        text = gerar_resumo_vendas_dia_texto(
            operator_name=operator_name,
            date_label=date_label,
            generated_at=datetime.now().isoformat(),
            sales_count=data["sales_count"],
            totals=data["totals"],
            sales=data["sales"],
            products=data["products"],
            columns=COUPON_COLUMNS,
        )
        self._print_text_document(
            text,
            title="Imprimir resumo de vendas do dia",
            file_prefix="resumo_vendas_dia",
            success_title="Resumo do dia",
        )

    def open_cash_withdrawal_dialog(self):
        self._ensure_cash_tables()
        sess = self._get_current_session()
        if not sess:
            QMessageBox.warning(self, "Sangria", "Abra o caixa antes de registrar sangria.")
            return

        session_id, _opened_at, opened_by, opening_cash, cash_sales_total = sess
        operator_name = self._cash_session_operator_name(opened_by)
        sales_totals = self._session_sales_totals(int(session_id), float(cash_sales_total or 0.0))
        movement_totals = self._session_cash_movement_totals(int(session_id))
        available_cash = (
            float(opening_cash or 0.0)
            + float(sales_totals.get("cash", 0.0) or 0.0)
            + float(movement_totals.get("entries", 0.0) or 0.0)
            - float(movement_totals.get("withdrawals", 0.0) or 0.0)
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Sangria de caixa")
        lay = QFormLayout(dlg)
        lbl_info = QLabel(
            f"Caixa #{session_id} | Operador: {operator_name}\n"
            f"Dinheiro estimado disponível: {self._money(available_cash)}"
        )
        sp_value = QDoubleSpinBox()
        sp_value.setRange(0.01, 9999999.99)
        sp_value.setDecimals(2)
        sp_value.setSingleStep(10.0)
        sp_value.setPrefix("R$ ")
        sp_value.setValue(0.01)
        ed_reason = QLineEdit()
        ed_reason.setPlaceholderText("Motivo da sangria")
        lay.addRow(lbl_info)
        lay.addRow("Valor:", sp_value)
        lay.addRow("Motivo:", ed_reason)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Registrar sangria")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)

        if dlg.exec() != QDialog.Accepted:
            return

        value = round(float(sp_value.value() or 0.0), 2)
        reason = ed_reason.text().strip() or "Sangria de caixa"
        if value <= 0:
            QMessageBox.warning(self, "Sangria", "Informe um valor maior que zero.")
            return
        if value - available_cash > 0.01:
            if QMessageBox.question(
                self,
                "Sangria",
                "O valor informado é maior que o dinheiro estimado em caixa.\nDeseja registrar mesmo assim?",
            ) != QMessageBox.Yes:
                return

        created_at = datetime.now().isoformat()
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            INSERT INTO cash_movements (session_id, type, value, reason, timestamp)
            VALUES (?, 'sangria', ?, ?, ?)
            """,
            (int(session_id), value, reason, created_at),
        )
        conn.commit()
        conn.close()

        text = gerar_sangria_caixa_texto(
            session_id=session_id,
            operator_name=operator_name,
            value=value,
            reason=reason,
            created_at=created_at,
            columns=COUPON_COLUMNS,
        )
        self._print_text_document(
            text,
            title="Imprimir comprovante de sangria",
            file_prefix="sangria_caixa",
            success_title="Sangria",
        )
        QMessageBox.information(self, "Sangria", f"Sangria registrada: {self._money(value)}")

    def _cash_session_operations_summary(self, opened_at: str, closed_at: str) -> dict[str, dict]:
        summary = {
            "returns": {"count": 0, "qty": 0, "total": 0.0, "lines": []},
            "exchanges": {"count": 0, "qty": 0, "difference": 0.0, "lines": []},
        }
        try:
            conn = sqlite3.connect(self._db_path)
            return_rows = conn.execute(
                """
                SELECT
                    r.sale_id,
                    r.qty,
                    r.value,
                    COALESCE(p.name, 'Produto #' || r.product_id) AS product_name
                  FROM return_records r
                  LEFT JOIN products p ON p.id = r.product_id
                 WHERE r.created_at >= ?
                   AND r.created_at <= ?
                 ORDER BY r.created_at ASC, r.id ASC
                """,
                (opened_at, closed_at),
            ).fetchall()
            exchange_rows = conn.execute(
                """
                SELECT sale_id, qty, old_product_name, new_product_name, difference_value
                  FROM exchange_records
                 WHERE created_at >= ?
                   AND created_at <= ?
                 ORDER BY created_at ASC, id ASC
                """,
                (opened_at, closed_at),
            ).fetchall()
            conn.close()

            for sale_id, qty, value, product_name in return_rows:
                qty_int = int(qty or 0)
                value_float = float(value or 0.0)
                summary["returns"]["count"] += 1
                summary["returns"]["qty"] += qty_int
                summary["returns"]["total"] += value_float
                summary["returns"]["lines"].append(
                    {
                        "sale_id": int(sale_id or 0),
                        "qty": qty_int,
                        "product": product_name or "Produto",
                        "value": value_float,
                    }
                )

            for sale_id, qty, old_name, new_name, difference in exchange_rows:
                qty_int = int(qty or 0)
                diff_float = float(difference or 0.0)
                summary["exchanges"]["count"] += 1
                summary["exchanges"]["qty"] += qty_int
                summary["exchanges"]["difference"] += diff_float
                summary["exchanges"]["lines"].append(
                    {
                        "sale_id": int(sale_id or 0),
                        "qty": qty_int,
                        "old_product": old_name or "Produto anterior",
                        "new_product": new_name or "Produto novo",
                        "difference": diff_float,
                    }
                )
        except Exception:
            pass
        return summary

    def _record_exchange_operation(self, data: dict, old_item: dict | None, new_product: dict | None):
        now = datetime.now().isoformat()
        old_qty = int((old_item or {}).get("qty", data.get("qty", 0)) or 0)
        new_qty = int(data.get("qty", 0) or 0)
        old_unit_price = float((old_item or {}).get("unit_price", 0.0) or 0.0)
        new_unit_price = float((new_product or {}).get("price", 0.0) or 0.0)
        old_value = old_unit_price * old_qty
        new_value = new_unit_price * new_qty
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            INSERT INTO exchange_records
                (
                    sale_id, sale_item_id, old_product_id, old_product_name,
                    new_product_id, new_product_name, qty, old_value, new_value,
                    difference_value, reason, created_at
                )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(data.get("sale_id")),
                int(data.get("sale_item_id")),
                int((old_item or {}).get("product_id", 0) or 0) or None,
                (old_item or {}).get("product_name") or "",
                int(data.get("new_product_id")),
                (new_product or {}).get("name") or f"Produto #{data.get('new_product_id')}",
                new_qty,
                old_value,
                new_value,
                new_value - old_value,
                data.get("reason") or "Troca de mercadoria",
                now,
            ),
        )
        conn.commit()
        conn.close()

    def open_cash_session(self):
        if self.current_cash_session_id is not None:
            QMessageBox.warning(self, "Caixa", "Já existe caixa aberto.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Abertura de Caixa")
        lay = QFormLayout(dlg)
        inp_operator = QLineEdit()
        inp_operator.setPlaceholderText("Operador")
        session_operator = str(getattr(current_session, "user_name", "") or "").strip()
        if session_operator:
            inp_operator.setText(session_operator)
        inp_opening = QLineEdit()
        inp_opening.setPlaceholderText("0,00")
        lay.addRow("Operador:", inp_operator)
        lay.addRow("Valor inicial (dinheiro):", inp_opening)
        btn = QPushButton("Abrir")
        btn.clicked.connect(dlg.accept)
        lay.addRow(btn)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            opening_cash = float((inp_opening.text() or "0").replace(",", "."))
        except Exception:
            QMessageBox.warning(self, "Caixa", "Valor inicial inválido.")
            return
        conn = sqlite3.connect(self._db_path)
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO cash_sessions (opened_at, opened_by, opening_cash, cash_sales_total)
            VALUES (?, ?, ?, 0)
            """,
            (datetime.now().isoformat(), inp_operator.text().strip() or session_operator or None, opening_cash),
        )
        conn.commit()
        self.current_cash_session_id = int(cur.lastrowid)
        conn.close()
        self._refresh_cash_session_label()
        QMessageBox.information(self, "Caixa", f"Caixa aberto. Saldo inicial: R$ {opening_cash:,.2f}")

    def close_cash_session(self):
        sess = self._get_current_session()
        if not sess:
            QMessageBox.warning(self, "Caixa", "Não existe caixa aberto.")
            return
        session_id, opened_at, opened_by, opening_cash, cash_sales_total = sess
        operator_name = (opened_by or str(getattr(current_session, "user_name", "") or "")).strip() or "Nao informado"
        sales_totals = self._session_sales_totals(int(session_id), float(cash_sales_total or 0.0))
        movement_totals = self._session_cash_movement_totals(int(session_id))
        cash_sales_total = sales_totals["cash"]
        cash_entries_total = float(movement_totals.get("entries", 0.0) or 0.0)
        cash_withdrawals_total = float(movement_totals.get("withdrawals", 0.0) or 0.0)
        expected = float(opening_cash or 0) + float(cash_sales_total or 0) + cash_entries_total - cash_withdrawals_total

        dlg = QDialog(self)
        dlg.setWindowTitle("Fechamento de Caixa")
        lay = QFormLayout(dlg)
        lbl_operator = QLabel(f"Operador: {operator_name}")
        lbl_expected = QLabel(f"Saldo esperado (dinheiro): R$ {expected:,.2f}")
        lbl_sales = QLabel(
            "Vendas no caixa: "
            f"Dinheiro R$ {sales_totals['cash']:,.2f} | "
            f"Pix R$ {sales_totals['pix']:,.2f} | "
            f"Cartão R$ {sales_totals['card']:,.2f} | "
            f"Carnê R$ {sales_totals['carne']:,.2f} | "
            f"Vale R$ {sales_totals['credit']:,.2f}"
        )
        lbl_movements = QLabel(
            f"Movimentos dinheiro: Entradas R$ {cash_entries_total:,.2f} | "
            f"Sangrias R$ {cash_withdrawals_total:,.2f}"
        )
        inp_closing = QLineEdit()
        inp_closing.setPlaceholderText("Valor contado em caixa")
        inp_manager = QLineEdit()
        inp_manager.setPlaceholderText("Obrigatório se houver diferença. Ex.: GER-000001")
        lay.addRow(lbl_operator)
        lay.addRow(lbl_expected)
        lay.addRow(lbl_sales)
        lay.addRow(lbl_movements)
        lay.addRow("Valor de fechamento:", inp_closing)
        lay.addRow("Gerente:", inp_manager)
        btn = QPushButton("Fechar")
        btn.clicked.connect(dlg.accept)
        lay.addRow(btn)
        if dlg.exec() != QDialog.Accepted:
            return

        try:
            closing = float((inp_closing.text() or "0").replace(",", "."))
        except Exception:
            QMessageBox.warning(self, "Caixa", "Valor de fechamento inválido.")
            return
        diff = closing - expected
        manager_input = (inp_manager.text() or "").strip()
        manager_id = None
        has_difference = abs(diff) >= 0.01

        if has_difference and not manager_input:
            QMessageBox.warning(self, "Caixa", "Fechamento com diferença exige ID ou código do gerente.")
            return
        manager_name = ""
        if manager_input:
            manager = self._manager_by_id(manager_input)
            if not manager:
                QMessageBox.warning(self, "Caixa", "ID/código informado não é de um gerente cadastrado.")
                return
            manager_id = manager["manager_id"]
            manager_name = manager["manager_name"]

        closed_at = datetime.now().isoformat()
        operations_summary = self._cash_session_operations_summary(opened_at, closed_at)
        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            UPDATE cash_sessions
               SET cash_sales_total = ?, closed_at = ?, closing_cash = ?, expected_cash = ?, diff_value = ?, manager_id = ?
             WHERE id = ?
            """,
            (cash_sales_total, closed_at, closing, expected, diff, manager_id, self.current_cash_session_id),
        )
        conn.commit()
        conn.close()
        self.current_cash_session_id = None
        self._refresh_cash_session_label()
        texto = gerar_fechamento_caixa_texto(
            session_id=session_id,
            opened_at=opened_at,
            closed_at=closed_at,
            opened_by=operator_name,
            opening_cash=opening_cash,
            cash_sales_total=cash_sales_total,
            pix_sales_total=sales_totals["pix"],
            card_sales_total=sales_totals["card"],
            carne_sales_total=sales_totals["carne"],
            credit_sales_total=sales_totals["credit"],
            sales_total=sales_totals["all"],
            cash_entries_total=cash_entries_total,
            cash_withdrawals_total=cash_withdrawals_total,
            expected_cash=expected,
            closing_cash=closing,
            diff_value=diff,
            manager_id=manager_id,
            manager_name=manager_name,
            returns_summary=operations_summary["returns"],
            exchanges_summary=operations_summary["exchanges"],
            columns=COUPON_COLUMNS,
        )
        self._print_text_document(
            texto,
            title="Imprimir fechamento de caixa",
            file_prefix="fechamento_caixa",
            success_title="Caixa",
        )
        QMessageBox.information(self, "Caixa", f"Caixa fechado. Diferença: R$ {diff:,.2f}")

    # =========================
    # Produtos
    # =========================
    def reload_products(self):
        """Recarrega produtos da API e reaplica filtro atual."""
        try:
            self.all_products = self.client.list_products()
            self._product_cache_by_id = {
                int(p["id"]): p for p in self.all_products if p.get("id") is not None
            }
            self.apply_filter()
        except Exception:
            # não estoura UI se API estiver inicializando / sem conexão
            return

    def apply_filter(self):
        q = (self.search.text() or "").strip().lower()

        if not q:
            self.filtered_products = list(self.all_products)
        else:
            out: list[dict] = []
            for p in self.all_products:
                name = (p.get("name") or "").lower()
                sku = (p.get("sku") or "").lower()
                barcode = (p.get("barcode") or "").lower()
                if q in name or (sku and q in sku) or (barcode and q in barcode):
                    out.append(p)
            self.filtered_products = out

        self.tbl_products.setRowCount(0)
        for p in self.filtered_products:
            row = self.tbl_products.rowCount()
            self.tbl_products.insertRow(row)
            photo_lbl = QLabel()
            photo_lbl.setFixedSize(40, 40)
            photo_lbl.setAlignment(Qt.AlignCenter)
            pix = self._load_product_pixmap(p.get("photo_path"), 36, 36)
            if pix is not None:
                photo_lbl.setPixmap(pix)
            else:
                photo_lbl.setText("—")
            self.tbl_products.setCellWidget(row, 0, photo_lbl)

            self.tbl_products.setItem(row, 1, QTableWidgetItem(str(p["id"])))
            self.tbl_products.setItem(row, 2, QTableWidgetItem(p.get("name") or ""))
            self.tbl_products.setItem(row, 3, QTableWidgetItem(p.get("sku") or ""))
            self.tbl_products.setItem(row, 4, QTableWidgetItem(f"R$ {float(p.get('price', 0.0)):,.2f}"))
            self.tbl_products.setItem(row, 5, QTableWidgetItem(str(p.get("stock_qty", 0))))

        self.tbl_products.resizeColumnsToContents()

        # seleciona a primeira linha automaticamente (boa UX pro Enter)
        if self.tbl_products.rowCount() > 0 and self.tbl_products.currentRow() < 0:
            self.tbl_products.selectRow(0)
        self.update_selected_photo_preview()

    def _load_product_pixmap(self, photo_path: str | None, w: int, h: int) -> QPixmap | None:
        if not photo_path:
            return None
        pix = QPixmap(photo_path)
        if pix.isNull():
            return None
        return pix.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def update_selected_photo_preview(self):
        row = self.tbl_products.currentRow()
        if row < 0:
            self.lbl_product_photo.setPixmap(QPixmap())
            self.lbl_product_photo.setText("Sem foto")
            return
        try:
            pid = int(self.tbl_products.item(row, 1).text())
        except Exception:
            self.lbl_product_photo.setPixmap(QPixmap())
            self.lbl_product_photo.setText("Sem foto")
            return
        prod = self._product_cache_by_id.get(pid, {})
        pix = self._load_product_pixmap(prod.get("photo_path"), 120, 120)
        if pix is None:
            self.lbl_product_photo.setPixmap(QPixmap())
            self.lbl_product_photo.setText("Sem foto")
        else:
            self.lbl_product_photo.setText("")
            self.lbl_product_photo.setPixmap(pix)

    def open_price_query_dialog(self):
        if not self.all_products:
            self.reload_products()
        if not self.all_products:
            QMessageBox.information(self, "Consulta preço", "Não há produtos carregados para consulta.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Consulta preço")
        dlg.resize(760, 520)
        layout = QVBoxLayout(dlg)

        ed_query = QLineEdit()
        ed_query.setPlaceholderText("Digite nome, SKU ou código de barras...")
        ed_query.setText(self.search.text().strip() or self.ed_barcode.text().strip())
        layout.addWidget(ed_query)

        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(["ID", "Produto", "SKU", "Preço", "Estoque"])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col in range(2, table.columnCount()):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(table, 1)

        lbl_detail = QLabel("Selecione um produto para ver o preço.")
        lbl_detail.setStyleSheet("font-size: 18px; font-weight: 900; color: #22d3ee;")
        layout.addWidget(lbl_detail)

        def money(value) -> str:
            return f"R$ {float(value or 0.0):,.2f}"

        def selected_product() -> dict | None:
            row = table.currentRow()
            if row < 0:
                return None
            try:
                product_id = int(table.item(row, 0).text())
            except Exception:
                return None
            return self._product_cache_by_id.get(product_id)

        def update_detail():
            if table.rowCount() == 0:
                query_text = ed_query.text().strip()
                lbl_detail.setText(
                    f"Nenhum produto encontrado para: {query_text}" if query_text else "Digite ou bipe um código para consultar."
                )
                return
            product = selected_product()
            if not product:
                lbl_detail.setText("Selecione um produto para ver o preço.")
                return
            promo = product.get("promo_price") or product.get("promotional_price")
            promo_text = f" | Promo: {money(promo)}" if promo not in (None, "", 0, 0.0) else ""
            variation = product.get("grade") or product.get("color") or product.get("size_qty_map") or product.get("color_qty_map") or "-"
            lbl_detail.setText(
                "\n".join(
                    [
                        f"Descrição: {product.get('name') or ''}",
                        f"Código: {product.get('barcode') or '-'} | SKU: {product.get('sku') or '-'}",
                        f"Preço: {money(product.get('price'))}{promo_text} | Estoque: {product.get('stock_qty', 0)}",
                        f"Categoria: {product.get('category') or '-'} | Marca: {product.get('brand') or '-'}",
                        f"Variação: {variation}",
                    ]
                )
            )

        def render():
            query = (ed_query.text() or "").strip().lower()
            table.setRowCount(0)
            for product in self.all_products:
                haystack = " ".join(
                    str(product.get(key) or "")
                    for key in ("name", "sku", "barcode", "category", "brand")
                ).lower()
                if query and query not in haystack:
                    continue
                row = table.rowCount()
                table.insertRow(row)
                table.setItem(row, 0, QTableWidgetItem(str(product.get("id"))))
                table.setItem(row, 1, QTableWidgetItem(str(product.get("name") or "")))
                table.setItem(row, 2, QTableWidgetItem(str(product.get("sku") or "")))
                table.setItem(row, 3, QTableWidgetItem(money(product.get("price"))))
                table.setItem(row, 4, QTableWidgetItem(str(product.get("stock_qty", 0))))
            table.resizeRowsToContents()
            if table.rowCount() > 0:
                table.selectRow(0)
            update_detail()

        btn_close = QPushButton("Fechar")
        btn_close.setAutoDefault(False)
        btn_close.setDefault(False)
        btn_close.clicked.connect(dlg.reject)
        buttons = QDialogButtonBox()
        buttons.addButton(btn_close, QDialogButtonBox.RejectRole)
        layout.addWidget(buttons)

        ed_query.textChanged.connect(render)
        ed_query.returnPressed.connect(render)
        table.itemSelectionChanged.connect(update_detail)
        render()
        ed_query.selectAll()
        ed_query.setFocus()
        dlg.exec()

    def open_manual_item_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Produto sem cadastro")
        dlg.setMinimumWidth(420)
        form = QFormLayout(dlg)

        ed_name = QLineEdit()
        ed_name.setPlaceholderText("Ex.: Produto avulso, ajuste, serviço")
        sp_qty = QSpinBox()
        sp_qty.setRange(1, 9999)
        sp_qty.setValue(int(self.sp_qty.value()) if hasattr(self, "sp_qty") else 1)
        sp_price = QDoubleSpinBox()
        sp_price.setRange(0.01, 999999.99)
        sp_price.setDecimals(2)
        sp_price.setPrefix("R$ ")
        sp_price.setValue(0.01)

        form.addRow("Descrição:", ed_name)
        form.addRow("Quantidade:", sp_qty)
        form.addRow("Preço unitário:", sp_price)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Adicionar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)

        ed_name.setFocus()
        if dlg.exec() != QDialog.Accepted:
            return

        name = ed_name.text().strip() or "Produto avulso"
        qty = int(sp_qty.value())
        unit_price = round(float(sp_price.value()), 2)
        if unit_price <= 0:
            QMessageBox.warning(self, "Produto sem cadastro", "Informe um preço maior que zero.")
            return

        self._add_to_cart(
            0,
            name,
            qty,
            unit_price,
            size="",
            color="",
            is_manual=True,
        )
        self.search.setFocus()

    def _selected_product(self) -> dict | None:
        row = self.tbl_products.currentRow()
        if row < 0:
            return None
        pid = int(self.tbl_products.item(row, 1).text())
        name = self.tbl_products.item(row, 2).text()
        stock_txt = self.tbl_products.item(row, 5).text()
        try:
            stock_qty = int(stock_txt)
        except Exception:
            stock_qty = 0
        unit_price = 0.0
        for p in self.all_products:
            if int(p.get("id", -1)) == pid:
                unit_price = float(p.get("price", 0.0) or 0.0)
                break
        return {"product_id": pid, "name": name, "stock_qty": stock_qty, "unit_price": unit_price}

    # =========================
    # Carrinho
    # =========================
    @staticmethod
    def _scan_candidates(scanned_text: str) -> list[str]:
        raw = (scanned_text or "").strip()
        candidates: list[str] = []

        def add(value):
            value = str(value or "").strip()
            if value and value not in candidates:
                candidates.append(value)

        add(raw)

        # Etiquetas QR do estoque usam: ID:...|SKU:...|NOME:...|BARCODE:...
        fields = {}
        for part in raw.replace("\r", "|").replace("\n", "|").split("|"):
            if ":" not in part:
                continue
            key, value = part.split(":", 1)
            fields[key.strip().upper()] = value.strip()

        for key in ("BARCODE", "CODIGO", "CÓDIGO", "SKU", "ID"):
            add(fields.get(key))

        return candidates

    def add_by_barcode(self):
        scanned = (self.ed_barcode.text() or "").strip()
        codes = self._scan_candidates(scanned)
        if not codes:
            return

        target = None
        for p in self.all_products:
            b = (p.get("barcode") or "").strip()
            s = (p.get("sku") or "").strip()
            pid = str(p.get("id") or "").strip()
            values = {v for v in (b, s, pid) if v}
            values_upper = {v.upper() for v in values}
            if any(code in values or code.upper() in values_upper for code in codes):
                target = p
                break

        if not target:
            QMessageBox.warning(self, "Código de barras", f"Código não encontrado: {scanned}")
            self.ed_barcode.selectAll()
            return

        self.tbl_products.clearSelection()
        for row in range(self.tbl_products.rowCount()):
            try:
                pid = int(self.tbl_products.item(row, 1).text())
            except Exception:
                continue
            if pid == int(target["id"]):
                self.tbl_products.selectRow(row)
                break

        picked = self._pick_grade_for_product(target)
        if picked is None:
            return
        size, color = picked
        self._add_to_cart(
            int(target["id"]),
            target.get("name") or "",
            int(self.sp_qty.value()),
            float(target.get("price", 0.0) or 0.0),
            size=size,
            color=color,
        )
        self.ed_barcode.clear()
        self.ed_barcode.setFocus()

    def add_best_match_to_cart(self):
        """
        ENTER no campo de busca:
        - se tiver seleção na tabela, usa ela
        - senão, usa o primeiro item filtrado
        """
        sel = self._selected_product()
        if not sel and self.tbl_products.rowCount() > 0:
            self.tbl_products.selectRow(0)
            sel = self._selected_product()
        if not sel:
            return

        product = self._product_cache_by_id.get(int(sel["product_id"]), {})
        picked = self._pick_grade_for_product(product)
        if picked is None:
            return
        size, color = picked
        self._add_to_cart(
            sel["product_id"],
            sel["name"],
            int(self.sp_qty.value()),
            float(sel["unit_price"]),
            size=size,
            color=color,
        )

        # pós-ação: deixa pronto pra próxima
        self.search.selectAll()
        self.search.setFocus()

    def add_selected_to_cart(self):
        sel = self._selected_product()
        if not sel:
            QMessageBox.information(self, "Caixa", "Selecione um produto na lista (ou use a busca e Enter).")
            return
        product = self._product_cache_by_id.get(int(sel["product_id"]), {})
        picked = self._pick_grade_for_product(product)
        if picked is None:
            return
        size, color = picked
        self._add_to_cart(
            sel["product_id"],
            sel["name"],
            int(self.sp_qty.value()),
            float(sel["unit_price"]),
            size=size,
            color=color,
        )
        self.search.selectAll()
        self.search.setFocus()

    def _add_to_cart(
        self,
        product_id: int,
        name: str,
        qty: int,
        unit_price: float,
        size: str = "",
        color: str = "",
        is_manual: bool = False,
    ):
        if qty <= 0:
            return
        item_label = name
        if size or color:
            item_label = f"{name} [{size or color}]"

        # soma se já existir no carrinho
        for it in self.cart:
            same_registered = (
                int(product_id) > 0
                and it["product_id"] == product_id
                and (it.get("size") or "") == (size or "")
                and (it.get("color") or "") == (color or "")
            )
            same_manual = (
                int(product_id) <= 0
                and int(it.get("product_id", 0) or 0) <= 0
                and (it.get("base_name") or it.get("name") or "").casefold() == name.casefold()
                and round(float(it.get("unit_price", 0.0) or 0.0), 2) == round(float(unit_price or 0.0), 2)
            )
            if same_registered or same_manual:
                it["qty"] += qty
                self.render_cart()
                return

        self.cart.append(
            {
                "product_id": product_id,
                "name": item_label,
                "base_name": name,
                "qty": qty,
                "unit_price": float(unit_price),
                "size": size or "",
                "color": color or "",
                "is_manual": bool(is_manual or int(product_id) <= 0),
            }
        )
        self.render_cart()

    def render_cart(self):
        # evita loop do itemChanged enquanto recria a tabela
        self.tbl_cart.blockSignals(True)
        try:
            self.tbl_cart.setRowCount(0)

            for it in self.cart:
                row = self.tbl_cart.rowCount()
                self.tbl_cart.insertRow(row)
                self.tbl_cart.setItem(row, 0, QTableWidgetItem(it["name"]))

                qty_item = QTableWidgetItem(str(it["qty"]))
                qty_item.setTextAlignment(Qt.AlignCenter)
                self.tbl_cart.setItem(row, 1, qty_item)

                btn = QPushButton("X")
                btn.setProperty("row", row)
                btn.clicked.connect(self._remove_row_button_clicked)
                self.tbl_cart.setCellWidget(row, 2, btn)

            self.tbl_cart.resizeColumnsToContents()
            self.lbl_total.setText(f"Total itens: {sum(int(it['qty']) for it in self.cart)}")
            self.update_totals()
        finally:
            self.tbl_cart.blockSignals(False)

    def _remove_row_button_clicked(self):
        btn = self.sender()
        if not btn:
            return
        row = btn.property("row")
        if row is None:
            return
        try:
            row = int(row)
        except Exception:
            return
        if 0 <= row < len(self.cart):
            self.cart.pop(row)
            self.render_cart()

    def remove_selected_from_cart(self):
        row = self.tbl_cart.currentRow()
        if row < 0:
            return
        if 0 <= row < len(self.cart):
            self.cart.pop(row)
            self.render_cart()

    def clear_cart(self):
        self.cart.clear()
        self.render_cart()

    def on_payment_changed(self):
        is_carne = self.cmb_payment.currentText() == "Carnê"
        is_cash = self.cmb_payment.currentText() == "Dinheiro"
        self.sp_installments.setEnabled(is_carne)
        self.sp_interest.setEnabled(is_carne)
        self.lbl_cash_received.setVisible(is_cash)
        self.sp_cash_received.setVisible(is_cash)
        self.lbl_cash_change.setVisible(is_cash)
        if not is_carne:
            self.sp_installments.setValue(1)
            self.sp_interest.setValue(0.0)
        if not is_cash:
            self.sp_cash_received.setValue(0.0)
        if self.cmb_payment.currentText() != "Vale Crédito":
            self._selected_credit = None
            self.lbl_credit_selected.setText("Vale crédito: nenhum")
        self.update_totals()

    def update_totals(self):
        total_base = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
        freight = self._delivery_freight_value()
        sale_base = total_base + freight
        if freight > 0.0:
            self.lbl_total_value.setText(f"Produtos: R$ {total_base:,.2f} | Frete: R$ {freight:,.2f}")
        else:
            self.lbl_total_value.setText(f"Total da venda: R$ {total_base:,.2f}")

        if self.cmb_payment.currentText() == "Carnê":
            juros = float(self.sp_interest.value()) / 100.0
            parcelas = int(self.sp_installments.value())
            total_com_juros = sale_base * (1.0 + juros)
            valor_parcela = total_com_juros / parcelas if parcelas > 0 else total_com_juros
        else:
            parcelas = 1
            total_com_juros = sale_base
            valor_parcela = sale_base

        self.lbl_total_with_interest.setText(f"Total com juros: R$ {total_com_juros:,.2f}")
        self.lbl_installment_value.setText(f"Valor da parcela: R$ {valor_parcela:,.2f} ({parcelas}x)")
        if self.cmb_payment.currentText() == "Dinheiro":
            cash_received = float(self.sp_cash_received.value())
            cash_diff = round(cash_received - total_com_juros, 2)
            if total_com_juros <= 0.0 or cash_diff >= 0.0:
                self.lbl_cash_change.setText(f"Troco: R$ {max(cash_diff, 0.0):,.2f}")
                self.lbl_cash_change.setStyleSheet("color:#22c55e; font-weight:700;")
            else:
                self.lbl_cash_change.setText(f"Falta: R$ {abs(cash_diff):,.2f}")
                self.lbl_cash_change.setStyleSheet("color:#f97316; font-weight:700;")
        else:
            self.lbl_cash_change.setText("Troco: R$ 0,00")
            self.lbl_cash_change.setStyleSheet("color:#22c55e; font-weight:700;")

    def _payment_method_code(self) -> str:
        label = self.cmb_payment.currentText()
        mapping = {"Dinheiro": "cash", "Pix": "pix", "Cartão": "card", "Carnê": "carne", "Vale Crédito": "credit"}
        return mapping.get(label, "cash")

    def _friendly_error(self, err: Exception) -> str:
        response = getattr(err, "response", None)
        if response is not None:
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    detail = payload.get("detail")
                    if detail:
                        return str(detail)
                if payload:
                    return str(payload)
            except Exception:
                pass

            status_code = getattr(response, "status_code", None)
            if status_code:
                return f"Falha ao comunicar com o servidor. Código: {status_code}"

        message = str(err).strip()
        return message or "Não foi possível concluir a operação."

    def open_manual_expense(self):
        self.manual_expense_window = ManualPurchasePage(self.bus)
        self.manual_expense_window.show()

    def _ask_credit_difference_payment(self, difference: float) -> str | None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Pagamento da diferença")
        lay = QFormLayout(dlg)
        lbl_value = QLabel(f"Diferença a pagar: R$ {float(difference):,.2f}")
        cmb_payment = QComboBox()
        cmb_payment.addItems(["Dinheiro", "Pix", "Cartão"])
        lay.addRow(lbl_value)
        lay.addRow("Receber em:", cmb_payment)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)

        if dlg.exec() != QDialog.Accepted:
            return None
        return {"Dinheiro": "cash", "Pix": "pix", "Cartão": "card"}.get(cmb_payment.currentText(), "cash")

    def open_apply_credit_dialog(self) -> bool:
        dlg = QDialog(self)
        dlg.setWindowTitle("Usar vale crédito")
        lay = QFormLayout(dlg)
        customer_id, customer_name = self._selected_customer_from_combo()
        customer_credits = self._customer_active_credits(customer_id, customer_name)
        cmb_credit = QComboBox()
        cmb_credit.addItem("Selecionar crédito do cliente", None)
        for credit in customer_credits:
            kind_label = "Vale presente" if (credit.get("kind") or "").lower() == "gift" else "Vale crédito"
            cmb_credit.addItem(
                f"{credit['code']} | {kind_label} | {self._money(credit['balance'])}",
                credit["code"],
            )
        ed_code = QLineEdit()
        ed_code.setPlaceholderText("Bipe/digite o código do vale")
        lbl_info = QLabel("Selecione um crédito do cliente ou informe o código do vale crédito/vale presente.")
        if customer_id is not None and not customer_credits:
            lbl_info.setText("Cliente selecionado não possui créditos ativos. Você ainda pode bipar/digitar um código.")
        lay.addRow("Créditos do cliente:", cmb_credit)
        lay.addRow("Código:", ed_code)
        lay.addRow(lbl_info)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)
        ed_code.returnPressed.connect(dlg.accept)

        if dlg.exec() != QDialog.Accepted:
            return False
        selected_code = (ed_code.text() or "").strip() or (cmb_credit.currentData() or "")
        if not selected_code:
            QMessageBox.warning(self, "Vale crédito", "Selecione um crédito ou informe o código do vale.")
            return False
        credit = self._find_credit(selected_code)
        if not credit:
            QMessageBox.warning(self, "Vale crédito", "Vale não encontrado.")
            return False
        if credit["status"] != "active" or float(credit["balance"] or 0.0) <= 0:
            QMessageBox.warning(self, "Vale crédito", "Vale sem saldo disponível.")
            return False

        try:
            _customer_id, customer_name = self._resolve_credit_customer(credit, update_combo=True)
        except ValueError as e:
            QMessageBox.warning(self, "Vale crédito", str(e))
            return False

        self.cmb_payment.setCurrentText("Vale Crédito")
        self._selected_credit = credit
        customer_part = f" | cliente {customer_name}" if customer_name else ""
        self.lbl_credit_selected.setText(
            f"Vale crédito: {credit['code']} | saldo {self._money(credit['balance'])}{customer_part}"
        )
        self._refresh_customer_financial_summary()
        return True

    def open_gift_card_dialog(self):
        if self.current_cash_session_id is None:
            QMessageBox.warning(self, "Vale presente", "Abra o caixa antes de vender vale presente.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Comprar vale presente")
        lay = QFormLayout(dlg)
        ed_value = QLineEdit()
        ed_value.setPlaceholderText("0,00")
        cmb_customer = QComboBox()
        cmb_customer.addItem("Sem cliente definido", None)
        for i in range(self.cmb_customer.count()):
            data = self.cmb_customer.itemData(i)
            text = self.cmb_customer.itemText(i)
            if data is not None:
                cmb_customer.addItem(text, data)
        cmb_payment = QComboBox()
        cmb_payment.addItems(["Dinheiro", "Pix", "Cartão"])
        lay.addRow("Valor do vale:", ed_value)
        lay.addRow("Cliente:", cmb_customer)
        lay.addRow("Recebido em:", cmb_payment)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return

        try:
            value = float((ed_value.text() or "0").replace(".", "").replace(",", "."))
        except Exception:
            QMessageBox.warning(self, "Vale presente", "Valor inválido.")
            return
        if value <= 0:
            QMessageBox.warning(self, "Vale presente", "Informe um valor maior que zero.")
            return

        customer_id = cmb_customer.currentData()
        customer_name = self._name_from_combo_label(cmb_customer.currentText()) if customer_id is not None else ""
        credit = self._create_credit(
            value,
            kind="gift",
            customer_id=customer_id,
            customer_name=customer_name,
            reason="Compra de vale presente",
        )
        payment = {"Dinheiro": "cash", "Pix": "pix", "Cartão": "card"}.get(cmb_payment.currentText(), "cash")
        self._record_cash_session_sale(None, payment, value, credit["created_at"])

        text = gerar_credito_cliente_texto(
            credit["code"],
            credit["balance"],
            customer_name=customer_name,
            kind="gift",
            created_at=credit["created_at"],
            columns=COUPON_COLUMNS,
        )
        self._print_text_document(
            text,
            "Imprimir vale presente",
            "vale_presente",
            "Vale presente",
            qr_payload=credit["code"],
            qr_title="QR CODE VALE PRESENTE",
        )

    def open_return_dialog(self):
        try:
            sales = self.client.list_sales()
        except Exception as e:
            QMessageBox.critical(self, "Troca/Devolução", self._friendly_error(e))
            return
        if not sales:
            QMessageBox.warning(self, "Troca/Devolução", "Nenhuma venda encontrada.")
            return

        sales_by_id = {int(s.get("id", 0) or 0): s for s in sales}
        dlg = QDialog(self)
        dlg.setWindowTitle("Troca / Devolução")
        dlg.setMinimumWidth(860)
        lay = QFormLayout(dlg)

        ed_scan = QLineEdit()
        ed_scan.setPlaceholderText("Bipe/insira o código do cupom. Ex: VENDA-123 ou #123")
        cmb_sale = QComboBox()
        tbl_items = QTableWidget(0, 5)
        tbl_items.setHorizontalHeaderLabels(["Sel.", "Produto", "Disp.", "Qtd devolver", "Valor"])
        tbl_items.setSelectionBehavior(QAbstractItemView.SelectRows)
        tbl_items.setSelectionMode(QAbstractItemView.MultiSelection)
        tbl_items.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl_items.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tbl_items.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        tbl_items.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        tbl_items.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        tbl_items.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        tbl_items.verticalHeader().setVisible(False)
        cmb_customer = QComboBox()
        cmb_customer.addItem("Consumidor Final", None)
        for i in range(self.cmb_customer.count()):
            data = self.cmb_customer.itemData(i)
            text = self.cmb_customer.itemText(i)
            if data is not None:
                cmb_customer.addItem(text, data)
        ed_reason = QLineEdit("Devolução de mercadoria")
        lbl_credit = QLabel("Valor devolução: R$ 0,00")

        for sale in sales:
            sale_id = int(sale.get("id", 0) or 0)
            label = f"#{sale_id} - {str(sale.get('created_at') or '')[:16]} - R$ {float(sale.get('total', 0.0) or 0.0):,.2f}"
            cmb_sale.addItem(label, sale_id)

        def item_label(item: dict) -> str:
            product_name = item.get("product_name") or f"Produto #{item.get('product_id')}"
            size = item.get("size") or ""
            color = item.get("color") or ""
            grade = f" [{size or color}]" if size or color else ""
            unit_price = float(item.get("unit_price", 0.0) or 0.0)
            return f"{product_name}{grade} - R$ {unit_price:,.2f}"

        def selected_return_items() -> list[tuple[dict, int, float]]:
            selected: list[tuple[dict, int, float]] = []
            for row in range(tbl_items.rowCount()):
                check_item = tbl_items.item(row, 0)
                if not check_item or check_item.checkState() != Qt.CheckState.Checked:
                    continue
                data = check_item.data(Qt.ItemDataRole.UserRole) or {}
                qty_widget = tbl_items.cellWidget(row, 3)
                qty = int(qty_widget.value()) if isinstance(qty_widget, QSpinBox) else 0
                if qty <= 0:
                    continue
                unit_price = float(data.get("unit_price", 0.0) or 0.0)
                selected.append((data, qty, unit_price * qty))
            return selected

        def update_credit(*_args):
            value = 0.0
            count = 0
            tbl_items.blockSignals(True)
            for row in range(tbl_items.rowCount()):
                check_item = tbl_items.item(row, 0)
                data = check_item.data(Qt.ItemDataRole.UserRole) if check_item else {}
                qty_widget = tbl_items.cellWidget(row, 3)
                qty = int(qty_widget.value()) if isinstance(qty_widget, QSpinBox) else 0
                unit_price = float((data or {}).get("unit_price", 0.0) or 0.0)
                line_value = unit_price * qty
                value_item = tbl_items.item(row, 4)
                if value_item:
                    value_item.setText(f"R$ {line_value:,.2f}")
                if check_item and check_item.checkState() == Qt.CheckState.Checked:
                    value += line_value
                    count += 1
            tbl_items.blockSignals(False)
            sale = sales_by_id.get(int(cmb_sale.currentData() or 0), {})
            payment_method = str(sale.get("payment_method") or "").strip().lower()
            action_label = "Baixa carnê" if payment_method == "carne" else "Crédito"
            lbl_credit.setText(f"{action_label}: R$ {value:,.2f} | Itens selecionados: {count}")

        def populate_items():
            tbl_items.blockSignals(True)
            tbl_items.setRowCount(0)
            sale = sales_by_id.get(int(cmb_sale.currentData() or 0), {})
            for item in sale.get("items", []):
                sold_qty = int(item.get("qty", 0) or 0)
                returned = self._returned_qty(int(item.get("id", 0) or 0))
                available = max(0, sold_qty - returned)
                if available <= 0:
                    continue
                data = dict(item)
                data["available_qty"] = available

                row = tbl_items.rowCount()
                tbl_items.insertRow(row)
                check_item = QTableWidgetItem()
                check_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                check_item.setCheckState(Qt.CheckState.Unchecked)
                check_item.setData(Qt.ItemDataRole.UserRole, data)
                tbl_items.setItem(row, 0, check_item)
                tbl_items.setItem(row, 1, QTableWidgetItem(item_label(data)))
                tbl_items.setItem(row, 2, QTableWidgetItem(str(available)))
                qty_widget = QSpinBox()
                qty_widget.setRange(1, available)
                qty_widget.setValue(available)
                qty_widget.valueChanged.connect(update_credit)
                tbl_items.setCellWidget(row, 3, qty_widget)
                unit_price = float(data.get("unit_price", 0.0) or 0.0)
                tbl_items.setItem(row, 4, QTableWidgetItem(f"R$ {unit_price * available:,.2f}"))
            tbl_items.blockSignals(False)

            local_customer = self._sale_customer_from_local(int(cmb_sale.currentData() or 0))
            cid = local_customer.get("customer_id")
            if cid is not None:
                idx = cmb_customer.findData(int(cid))
                if idx >= 0:
                    cmb_customer.setCurrentIndex(idx)
            update_credit()

        def select_all_items():
            tbl_items.blockSignals(True)
            for row in range(tbl_items.rowCount()):
                check_item = tbl_items.item(row, 0)
                if check_item:
                    check_item.setCheckState(Qt.CheckState.Checked)
                qty_widget = tbl_items.cellWidget(row, 3)
                if isinstance(qty_widget, QSpinBox):
                    qty_widget.setValue(qty_widget.maximum())
            tbl_items.blockSignals(False)
            update_credit()

        def clear_selected_items():
            tbl_items.blockSignals(True)
            for row in range(tbl_items.rowCount()):
                check_item = tbl_items.item(row, 0)
                if check_item:
                    check_item.setCheckState(Qt.CheckState.Unchecked)
            tbl_items.blockSignals(False)
            update_credit()

        def select_scanned_sale():
            sale_id = self._extract_sale_id(ed_scan.text())
            if sale_id is None:
                return
            idx = cmb_sale.findData(int(sale_id))
            if idx >= 0:
                cmb_sale.setCurrentIndex(idx)
            else:
                QMessageBox.warning(dlg, "Cupom", f"Venda #{sale_id} não encontrada.")

        ed_scan.returnPressed.connect(select_scanned_sale)
        cmb_sale.currentIndexChanged.connect(populate_items)
        tbl_items.itemChanged.connect(update_credit)

        lay.addRow("Leitor cupom:", ed_scan)
        lay.addRow("Venda:", cmb_sale)
        lay.addRow("Itens devolvidos:", tbl_items)
        row_select = QHBoxLayout()
        btn_select_all = QPushButton("Selecionar todos")
        btn_select_all.clicked.connect(select_all_items)
        btn_clear_selected = QPushButton("Limpar seleção")
        btn_clear_selected.clicked.connect(clear_selected_items)
        row_select.addWidget(btn_select_all)
        row_select.addWidget(btn_clear_selected)
        row_select.addStretch(1)
        lay.addRow("", row_select)
        lay.addRow("Cliente:", cmb_customer)
        lay.addRow("Motivo:", ed_reason)
        lay.addRow(lbl_credit)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)
        populate_items()

        if dlg.exec() != QDialog.Accepted:
            return
        selected_items = selected_return_items()
        if not selected_items:
            QMessageBox.warning(self, "Troca/Devolução", "Selecione ao menos um item para devolução.")
            return

        sale_id = int(cmb_sale.currentData())
        sale = sales_by_id.get(sale_id, {})
        payment_method = str(sale.get("payment_method") or "").strip().lower()
        is_carne_return = payment_method == "carne"
        value = sum(line_value for _, _, line_value in selected_items)
        customer_id = cmb_customer.currentData()
        customer_name = self._name_from_combo_label(cmb_customer.currentText()) if customer_id is not None else "Consumidor Final"
        reason = ed_reason.text().strip() or "Devolução de mercadoria"

        try:
            for item, qty, _line_value in selected_items:
                grade = (item.get("size") or item.get("color") or "").strip()
                self.client.adjust_stock(
                    int(item.get("product_id")),
                    int(qty),
                    f"{reason} - venda #{sale_id} - item #{int(item.get('id'))}",
                    grade=grade or None,
                )
            credit = None
            carne_settlement = None
            return_method = "carne_writeoff" if is_carne_return else "credit"
            if is_carne_return:
                carne_settlement = self._settle_carne_return_receivables(sale_id, value, reason)
            else:
                credit = self._create_credit(
                    value,
                    kind="return",
                    customer_id=customer_id,
                    customer_name=customer_name,
                    origin_sale_id=sale_id,
                    reason=reason,
                )
            conn = sqlite3.connect(self._db_path)
            for item, qty, line_value in selected_items:
                conn.execute(
                    """
                    INSERT INTO return_records
                        (sale_id, sale_item_id, product_id, qty, value, credit_id, created_at, return_method, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sale_id,
                        int(item.get("id")),
                        int(item.get("product_id")),
                        int(qty),
                        float(line_value),
                        int(credit["id"]) if credit is not None else None,
                        (credit["created_at"] if credit is not None else datetime.now().isoformat()),
                        return_method,
                        reason,
                    ),
                )
            conn.commit()
            conn.close()
            self.reload_products()
            if is_carne_return:
                now = datetime.now().isoformat()
                text = gerar_comprovante_devolucao_carne_texto(
                    sale_id,
                    value,
                    settled_value=(carne_settlement or {}).get("settled_value", 0.0),
                    customer_name=customer_name,
                    reason=reason,
                    created_at=now,
                    settled_installments=(carne_settlement or {}).get("installments", []),
                    remaining_value=(carne_settlement or {}).get("remaining_value", 0.0),
                    columns=COUPON_COLUMNS,
                )
                self._print_text_document(
                    text,
                    "Imprimir comprovante devolução carnê",
                    "devolucao_carne",
                    "Devolução carnê",
                )
                settled_value = float((carne_settlement or {}).get("settled_value", 0.0) or 0.0)
                msg_detail = f"Baixa no carnê: {self._money(settled_value)}"
            else:
                text = gerar_credito_cliente_texto(
                    credit["code"],
                    credit["balance"],
                    customer_name=customer_name,
                    kind="return",
                    origin_sale_id=sale_id,
                    created_at=credit["created_at"],
                    columns=COUPON_COLUMNS,
                )
                self._print_text_document(
                    text,
                    "Imprimir vale crédito",
                    "vale_credito",
                    "Vale crédito",
                    qr_payload=credit["code"],
                    qr_title="QR CODE VALE CREDITO",
                )
                msg_detail = f"Crédito gerado: {credit['code']}"
            if self.bus and hasattr(self.bus, "emit"):
                self.bus.emit("stock_changed")
                self.bus.emit("sale_finalized", {"source": "return", "sale_id": sale_id})
            self._refresh_customer_financial_summary()
            QMessageBox.information(
                self,
                "Troca/Devolução",
                f"{len(selected_items)} item(ns) devolvido(s) ao estoque.\n{msg_detail}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Troca/Devolução", self._friendly_error(e))

    def open_exchange_dialog(self):
        try:
            sales = self.client.list_sales()
            if not sales:
                QMessageBox.warning(self, "Troca", "Nenhuma venda encontrada para troca.")
                return
            products = self.client.list_products()
            if not products:
                QMessageBox.warning(self, "Troca", "Não há produtos cadastrados para substituição.")
                return

            dlg = SaleExchangeDialog(self, sales=sales, products=products)
            if dlg.exec() != QDialog.Accepted:
                return
            data = dlg.values()
            old_item = dlg.current_item()
            new_product = dlg.current_product()
            res = self.client.exchange_sale_item(**data)
            self._record_exchange_operation(data, old_item, new_product)
            self.reload_products()
            if self.bus and hasattr(self.bus, "emit"):
                self.bus.emit("stock_changed")
                self.bus.emit("sale_finalized", res)
            QMessageBox.information(self, "Troca", f"Troca registrada. Novo total: R$ {float(res.get('total', 0.0)):,.2f}")
        except Exception as e:
            QMessageBox.critical(self, "Troca", self._friendly_error(e))

    # =========================
    # Venda
    # =========================
    def finalize_sale(self):
        if not self.cart:
            QMessageBox.information(self, "Caixa", "Carrinho vazio.")
            return
        if self.current_cash_session_id is None:
            QMessageBox.warning(self, "Caixa", "Abra o caixa antes de finalizar venda.")
            return

        try:
            cart_snapshot = [dict(it) for it in self.cart]
            items = [
                {
                    "product_id": it["product_id"],
                    "qty": int(it["qty"]),
                    "size": (it.get("size") or None),
                    "color": None,
                    "product_name": it.get("base_name") or it.get("name") or "Produto avulso",
                    "unit_price": float(it.get("unit_price", 0.0) or 0.0),
                }
                for it in self.cart
            ]
            payment_method = self._payment_method_code()
            installments = int(self.sp_installments.value()) if payment_method == "carne" else 1
            interest_rate = float(self.sp_interest.value()) if payment_method == "carne" else 0.0
            total_base_preview = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
            customer_id, customer_name = self._selected_customer_from_combo()
            delivery_data = self._delivery_form_values(validate=True)
            if self._sale_channel_code() == "delivery" and delivery_data is None:
                return
            freight_value = float((delivery_data or {}).get("freight_value") or 0.0)
            total_sale_base_preview = total_base_preview + freight_value
            total_preview = total_sale_base_preview * (1.0 + (interest_rate / 100.0))
            credit_context: dict | None = None
            carne_approval: dict | None = None
            cash_received: float | None = None
            cash_change: float | None = None
            delivery_order: dict | None = None

            if payment_method == "carne":
                total_preview = round(total_preview, 2)
                carne_approval = self._validate_carne_policy(customer_id, customer_name, total_preview)
                if carne_approval is None:
                    return

            if payment_method == "cash":
                total_preview = round(total_preview, 2)
                cash_received = round(float(self.sp_cash_received.value()), 2)
                if total_preview > 0.0 and cash_received <= 0.0:
                    QMessageBox.warning(self, "Pagamento em dinheiro", "Informe o valor recebido em dinheiro.")
                    self.sp_cash_received.setFocus()
                    return
                if cash_received + 0.004 < total_preview:
                    QMessageBox.warning(
                        self,
                        "Pagamento em dinheiro",
                        f"Valor recebido insuficiente.\nTotal: R$ {total_preview:,.2f}\nRecebido: R$ {cash_received:,.2f}",
                    )
                    self.sp_cash_received.setFocus()
                    return
                cash_change = max(0.0, round(cash_received - total_preview, 2))

            if payment_method == "credit":
                installments = 1
                interest_rate = 0.0
                total_preview = total_sale_base_preview
                if not self._selected_credit and not self.open_apply_credit_dialog():
                    return
                if not self._selected_credit:
                    QMessageBox.warning(self, "Vale crédito", "Selecione um vale crédito para finalizar.")
                    return
                try:
                    customer_id, customer_name = self._resolve_credit_customer(self._selected_credit, update_combo=True)
                except ValueError as e:
                    QMessageBox.warning(self, "Vale crédito", str(e))
                    return

                credit_balance = float(self._selected_credit.get("balance", 0.0) or 0.0)
                if credit_balance <= 0.0:
                    QMessageBox.warning(self, "Vale crédito", "Vale sem saldo disponível.")
                    return

                credit_applied = min(total_preview, credit_balance)
                complement_value = max(0.0, total_preview - credit_balance)
                remaining_credit_value = max(0.0, credit_balance - total_preview)
                complement_payment_method = None
                if complement_value >= 0.01:
                    complement_payment_method = self._ask_credit_difference_payment(complement_value)
                    if not complement_payment_method:
                        return

                credit_context = {
                    "id": int(self._selected_credit["id"]),
                    "code": self._selected_credit["code"],
                    "kind": self._selected_credit.get("kind") or "credit",
                    "balance": credit_balance,
                    "applied": credit_applied,
                    "remaining": remaining_credit_value,
                    "complement": complement_value,
                    "complement_payment": complement_payment_method,
                    "customer_id": customer_id,
                    "customer_name": customer_name,
                }

            res = self.client.create_sale(
                items=items,
                payment_method=payment_method,
                installments=installments,
                interest_rate=interest_rate,
            )

            total_base = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
            total_sale_base = total_base + freight_value
            total_juros = total_sale_base * (1.0 + (interest_rate / 100.0))
            valor_parcela = total_juros / installments if installments > 0 else total_juros
            if payment_method == "cash" and cash_received is not None:
                cash_change = max(0.0, round(cash_received - round(total_juros, 2), 2))
            now_iso = datetime.now().isoformat()
            sale_id = int(res["id"])

            self.cart.clear()
            self.render_cart()
            self.reload_products()

            change_credit = None
            if payment_method == "credit" and credit_context:
                self._record_cash_session_sale(
                    sale_id,
                    "credit",
                    float(credit_context["applied"]),
                    now_iso,
                )
                if credit_context["remaining"] >= 0.01:
                    self._consume_credit(
                        int(credit_context["id"]),
                        float(credit_context["balance"]),
                        sale_id,
                        reason="Uso no PDV com reemissao de saldo",
                        clear_selected=False,
                    )
                    change_credit = self._create_credit(
                        float(credit_context["remaining"]),
                        kind=credit_context["kind"],
                        customer_id=credit_context["customer_id"],
                        customer_name=credit_context["customer_name"],
                        origin_sale_id=sale_id,
                        reason=f"Saldo remanescente do vale {credit_context['code']}",
                    )
                else:
                    self._consume_credit(
                        int(credit_context["id"]),
                        float(credit_context["applied"]),
                        sale_id,
                        clear_selected=False,
                    )

                if credit_context["complement"] >= 0.01 and credit_context["complement_payment"]:
                    self._record_cash_session_sale(
                        None,
                        credit_context["complement_payment"],
                        float(credit_context["complement"]),
                        now_iso,
                    )
            else:
                self._record_cash_session_sale(
                    sale_id,
                    payment_method,
                    float(total_juros),
                    now_iso,
                )

            conn = sqlite3.connect(self._db_path)
            for it in cart_snapshot:
                product_id = int(it.get("product_id", 0) or 0)
                product_name = it.get("base_name") or it.get("name") or "Produto avulso"
                unit_price = float(it.get("unit_price", 0.0) or 0.0)
                if product_id > 0:
                    for p in self.all_products:
                        if int(p.get("id", -1)) == product_id:
                            product_name = p.get("name") or product_name
                            unit_price = float(p.get("price", unit_price) or unit_price)
                            break
                conn.execute(
                    """
                    INSERT INTO customer_purchases
                        (sale_id, customer_id, customer_name, product_id, product_name, qty, total_value, purchased_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sale_id,
                        int(customer_id) if customer_id is not None else None,
                        customer_name,
                        product_id,
                        product_name,
                        int(it["qty"]),
                        float(unit_price) * int(it["qty"]),
                        now_iso,
                    ),
                )
            conn.commit()
            conn.close()

            if payment_method == "carne":
                self._record_carne_receivables(
                    sale_id=sale_id,
                    customer_id=customer_id,
                    customer_name=customer_name,
                    total=float(total_juros),
                    installments=installments,
                    created_at=now_iso,
                    manager_approval=carne_approval,
                )

            if delivery_data:
                delivery_order = self._record_delivery_order(
                    sale_id=sale_id,
                    customer_id=customer_id,
                    customer_name=customer_name,
                    created_at=now_iso,
                    delivery_data=delivery_data,
                )

            if self.bus:
                # estoque mudou e relatórios/dashboard dependem disso
                if hasattr(self.bus, "emit"):
                    self.bus.emit("stock_changed")
                    self.bus.emit("sale_finalized", res)
                    if delivery_order:
                        self.bus.emit("delivery_orders_changed", {"action": "created", "id": delivery_order.get("id")})
                else:
                    self.bus.stock_changed.emit()

            cupom_itens = [
                {
                    "product_id": it.get("product_id"),
                    "sku": (self._product_cache_by_id.get(int(it.get("product_id", 0)), {}).get("sku") or ""),
                    "name": it.get("name") or "",
                    "qty": int(it.get("qty", 0)),
                    "price": float(it.get("unit_price", 0.0) or 0.0),
                    "unit": "Pc",
                }
                for it in cart_snapshot
            ]
            customer_details = self._customer_details(customer_id)
            coupon_qr_payload = f"VENDA-{sale_id}"
            self._last_coupon_text = gerar_recibo_texto(
                sale_id,
                cupom_itens,
                float(total_juros),
                payment_method=payment_method,
                installments=installments if payment_method == "carne" else None,
                installment_value=valor_parcela if payment_method == "carne" else None,
                interest_rate=interest_rate if payment_method == "carne" else None,
                customer_name=customer_name,
                sale_datetime=now_iso,
                customer_document=customer_details.get("document"),
                customer_phone=(delivery_data or {}).get("customer_phone") or customer_details.get("phone"),
                columns=COUPON_COLUMNS,
                credit_code=credit_context["code"] if credit_context else None,
                credit_used=credit_context["applied"] if credit_context else None,
                extra_payment_method=credit_context["complement_payment"] if credit_context else None,
                extra_payment_value=credit_context["complement"] if credit_context else None,
                credit_change_code=change_credit["code"] if change_credit else None,
                credit_change_value=change_credit["balance"] if change_credit else None,
                cash_received=cash_received if payment_method == "cash" else None,
                cash_change=cash_change if payment_method == "cash" else None,
                sale_channel=self._sale_channel_code(),
                freight_value=freight_value if freight_value else None,
                delivery_address=(delivery_data or {}).get("delivery_address"),
                delivery_reference=(delivery_data or {}).get("delivery_reference"),
                delivery_carrier=(delivery_data or {}).get("carrier"),
                delivery_tracking_code=(
                    (delivery_order or {}).get("tracking_code") or delivery_code((delivery_order or {}).get("id"))
                    if delivery_order
                    else None
                ),
            )
            self._last_coupon_qr_payload = coupon_qr_payload
            if delivery_order:
                self._last_delivery_label_text = self._delivery_label_text(delivery_order)
                self._last_delivery_qr_payload = self._delivery_qr_payload(delivery_order)

            msg = f"Venda #{sale_id} registrada com sucesso!"
            msg += f"\nCliente: {customer_name}"
            if delivery_order:
                msg += f"\nDelivery: {delivery_code(delivery_order.get('id'))} | Frete R$ {freight_value:,.2f}"
            if payment_method == "credit" and credit_context:
                msg += f"\nVale usado: {credit_context['code']} | R$ {credit_context['applied']:,.2f}"
                if credit_context["complement"] >= 0.01 and credit_context["complement_payment"]:
                    label = self._payment_label_from_code(credit_context["complement_payment"])
                    msg += f"\nDiferença: R$ {credit_context['complement']:,.2f} em {label}"
                if change_credit:
                    msg += f"\nNovo vale do saldo: {change_credit['code']} | R$ {change_credit['balance']:,.2f}"
            elif payment_method == "carne":
                msg += f"\nCarnê: {installments}x de R$ {valor_parcela:,.2f} | Juros: {interest_rate:.2f}%"
                if carne_approval and carne_approval.get("required"):
                    msg += f"\nAprovado por: {carne_approval.get('manager_name')} {carne_approval.get('manager_code') or ('#' + str(carne_approval.get('manager_id')))}"
            elif payment_method == "cash" and cash_received is not None:
                msg += f"\nRecebido: R$ {cash_received:,.2f}"
                msg += f"\nTroco: R$ {float(cash_change or 0.0):,.2f}"
            ask_print = QMessageBox(self)
            ask_print.setWindowTitle("Venda finalizada")
            ask_print.setText(f"{msg}\n\nDeseja imprimir o cupom agora?")
            btn_confirm = ask_print.addButton("Confirmar impressão", QMessageBox.AcceptRole)
            ask_print.addButton("Cancelar impressão", QMessageBox.RejectRole)
            ask_print.setDefaultButton(None)
            ask_print.exec()
            if ask_print.clickedButton() == btn_confirm:
                self.print_last_coupon()
            if delivery_order:
                if QMessageBox.question(self, "Etiqueta delivery", "Deseja imprimir a etiqueta de delivery agora?") == QMessageBox.Yes:
                    self._print_text_document(
                        self._last_delivery_label_text or self._delivery_label_text(delivery_order),
                        "Imprimir etiqueta delivery",
                        "etiqueta_delivery",
                        "Etiqueta delivery",
                        qr_payload=self._last_delivery_qr_payload or self._delivery_qr_payload(delivery_order),
                        qr_title="QR CODE ENTREGA",
                    )
            if change_credit:
                change_text = gerar_credito_cliente_texto(
                    change_credit["code"],
                    change_credit["balance"],
                    customer_name=change_credit["customer_name"],
                    kind=change_credit["kind"],
                    origin_sale_id=sale_id,
                    created_at=change_credit["created_at"],
                    columns=COUPON_COLUMNS,
                )
                is_gift = (change_credit.get("kind") or "").lower() == "gift"
                self._print_text_document(
                    change_text,
                    "Imprimir saldo restante do vale",
                    "vale_saldo",
                    "Vale presente" if is_gift else "Vale crédito",
                    qr_payload=change_credit["code"],
                    qr_title="QR CODE VALE PRESENTE" if is_gift else "QR CODE VALE CREDITO",
                )
            self.cmb_payment.setCurrentText("Dinheiro")
            self.sp_installments.setValue(1)
            self.sp_interest.setValue(0.0)
            self.sp_cash_received.setValue(0.0)
            self._selected_credit = None
            self.lbl_credit_selected.setText("Vale crédito: nenhum")
            if delivery_order:
                self.cmb_sale_type.setCurrentText("Balcão")
                self.ed_delivery_phone.clear()
                self.ed_delivery_address.clear()
                self.ed_delivery_reference.clear()
                self.ed_delivery_carrier.clear()
                self.sp_delivery_freight.setValue(0.0)
                self.sp_delivery_packages.setValue(1)
                self.ed_delivery_notes.clear()
            self.on_customer_changed()
            self.search.setFocus()
        except Exception as e:
            QMessageBox.critical(self, "Erro ao finalizar venda", self._friendly_error(e))

    @staticmethod
    def _qrcode_image(payload: str, module_px: int = 6, border_modules: int = 4) -> QImage | None:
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
    def _apply_coupon_page_setup(printer: QPrinter, paper_height_mm: int, doc_name: str | None = None):
        if doc_name:
            printer.setDocName(doc_name)
        page_size = QPageSize(
            QSizeF(COUPON_PAPER_WIDTH_MM, paper_height_mm),
            QPageSize.Millimeter,
            "Cupom 80mm",
        )
        printer.setPageSize(page_size)
        printer.setPageOrientation(QPageLayout.Portrait)
        printer.setFullPage(True)
        printer.setPageMargins(
            QMarginsF(COUPON_MARGIN_MM, COUPON_MARGIN_MM, COUPON_MARGIN_MM, COUPON_MARGIN_MM),
            QPageLayout.Millimeter,
        )

    def _render_text_document(
        self,
        printer: QPrinter,
        text: str,
        qr_image: QImage | None,
        qr_payload: str | None,
        qr_title: str,
        paper_height_mm: int,
    ):
        painter = QPainter(printer)
        try:
            page_rect = printer.paperRect(QPrinter.Unit.DevicePixel)
            left = int(page_rect.left())
            top = int(page_rect.top())
            width = int(page_rect.width())

            font = QFont("Courier New", COUPON_FONT_SIZE)
            font.setStyleHint(QFont.Monospace)
            painter.setFont(font)
            metrics = QFontMetricsF(painter.font())
            line_height = max(int(metrics.lineSpacing()), 1)
            y = top + int(metrics.ascent())

            for line in text.splitlines():
                painter.drawText(left, y, line)
                y += line_height

            if qr_image is not None and not qr_image.isNull() and qr_payload:
                y += int(line_height * 0.8)
                title_font = QFont("Courier New", max(COUPON_FONT_SIZE - 1, 6))
                title_font.setStyleHint(QFont.Monospace)
                painter.setFont(title_font)
                title_metrics = QFontMetricsF(painter.font())

                title_width = int(title_metrics.horizontalAdvance(qr_title))
                painter.drawText(left + max((width - title_width) // 2, 0), y, qr_title)
                y += max(int(title_metrics.lineSpacing()), 1)

                qr_size = max(90, min(int(width * 0.62), int(line_height * 9)))
                qr_x = left + max((width - qr_size) // 2, 0)
                scaled_qr = qr_image.scaled(
                    qr_size,
                    qr_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                painter.drawImage(QRect(qr_x, y, qr_size, qr_size), scaled_qr)
                y += qr_size + max(int(title_metrics.lineSpacing()), 1)

                payload_width = int(title_metrics.horizontalAdvance(qr_payload))
                painter.drawText(left + max((width - payload_width) // 2, 0), y, qr_payload)
        finally:
            painter.end()

    def _print_text_document(
        self,
        text: str,
        title: str,
        file_prefix: str,
        success_title: str = "Cupom",
        qr_payload: str | None = None,
        qr_title: str = "QR CODE",
    ):
        try:
            out_dir = Path(settings.backup_dir) / "cupons"
            out_dir.mkdir(parents=True, exist_ok=True)
            file_path = out_dir / f"{file_prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            file_path.write_text(text, encoding="utf-8")
            qr_image = self._qrcode_image(qr_payload) if qr_payload else None

            if not QPrinterInfo.availablePrinters():
                QMessageBox.warning(
                    self,
                    success_title,
                    f"Nenhuma impressora instalada foi encontrada.\nArquivo salvo: {file_path}",
                )
                return

            printer = QPrinter(QPrinter.HighResolution)
            paper_height_mm = max(
                COUPON_PAPER_HEIGHT_MM,
                min(1000, 18 + int(text.count("\n") * 4.4) + (55 if qr_image is not None else 0)),
            )
            self._apply_coupon_page_setup(printer, paper_height_mm, file_path.name)

            preview = QPrintPreviewDialog(printer, self)
            preview.setWindowTitle(title)
            preview.resize(900, 700)
            preview.paintRequested.connect(
                lambda target_printer: self._render_text_document(
                    target_printer,
                    text,
                    qr_image,
                    qr_payload,
                    qr_title,
                    paper_height_mm,
                )
            )
            preview.exec()

            printer_name = printer.printerName() or "impressora selecionada"
            QMessageBox.information(
                self,
                success_title,
                f"Pré-visualização encerrada para {printer_name}.\nArquivo salvo: {file_path}",
            )
        except Exception as e:
            QMessageBox.critical(self, success_title, f"Falha ao imprimir: {e}")

    def print_last_coupon(self):
        if not self._last_coupon_text:
            QMessageBox.information(self, "Cupom", "Nenhuma venda finalizada para imprimir.")
            return

        self._print_text_document(
            self._last_coupon_text,
            title="Escolher impressora do cupom",
            file_prefix="cupom",
            success_title="Cupom",
            qr_payload=self._last_coupon_qr_payload,
            qr_title="QR CODE TROCA",
        )

    def on_cart_qty_changed(self, item: QTableWidgetItem):
        if item.column() != 1:
            return

        row = item.row()
        try:
            new_qty = int(item.text())
        except ValueError:
            new_qty = 1

        if new_qty <= 0:
            new_qty = 1

        if 0 <= row < len(self.cart):
            self.cart[row]["qty"] = new_qty
            self.render_cart()
