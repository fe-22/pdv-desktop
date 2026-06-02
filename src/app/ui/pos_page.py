from __future__ import annotations
import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRect, QSizeF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPixmap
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
)

from app.clients.api_client import ApiClient
from app.core.auth import current_session
from app.core.config import settings
from app.core.printer import gerar_credito_cliente_texto, gerar_fechamento_caixa_texto, gerar_recibo_texto
from app.core.qr_code import make_qr_matrix
from app.ui.manual_purchase_page import ManualPurchasePage
from app.ui.customers_window import CustomersWindow
from app.ui.sale_exchange_dialog import SaleExchangeDialog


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
        self._selected_credit: dict | None = None
        self._db_path = settings.db_file_path

        # eventos (atualização)
        if self.bus:
            self.bus.products_changed.connect(self.reload_products)
            self.bus.stock_changed.connect(self.reload_products)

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
        self.tbl_products.setHorizontalHeaderLabels(["Foto", "ID", "Nome", "SKU", "Preço", "Estoque"])
        self.tbl_products.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_products.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_products.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_products.setAlternatingRowColors(True)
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

        self.lbl_product_photo = QLabel("Sem foto")
        self.lbl_product_photo.setFixedSize(130, 130)
        self.lbl_product_photo.setAlignment(Qt.AlignCenter)
        self.lbl_product_photo.setStyleSheet("border: 1px solid #334155; border-radius: 8px; color: #94a3b8;")
        left.addWidget(self.lbl_product_photo, alignment=Qt.AlignLeft)

        btn_add = QPushButton("Adicionar ao carrinho (Enter)")
        btn_add.clicked.connect(self.add_selected_to_cart)
        left.addWidget(btn_add)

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

        # ações
        row_actions = QHBoxLayout()
        btn_open_cash = QPushButton("Abrir caixa")
        btn_open_cash.clicked.connect(self.open_cash_session)
        btn_close_cash = QPushButton("Fechar caixa")
        btn_close_cash.clicked.connect(self.close_cash_session)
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
        row_actions.addWidget(btn_open_cash)
        row_actions.addWidget(btn_close_cash)
        row_actions.addWidget(btn_remove)
        row_actions.addWidget(btn_clear)
        row_actions.addWidget(btn_expense)
        row_actions.addWidget(btn_exchange)
        row_actions.addWidget(btn_credit)
        row_actions.addWidget(btn_gift)
        right.addLayout(row_actions)

        btn_finalize = QPushButton("Finalizar venda")
        btn_finalize.clicked.connect(self.finalize_sale)
        right.addWidget(btn_finalize)

        btn_print_coupon = QPushButton("Imprimir cupom")
        btn_print_coupon.clicked.connect(self.print_last_coupon)
        right.addWidget(btn_print_coupon)

        root.addLayout(left, 2)
        root.addLayout(right, 1)

        # carga inicial
        self._ensure_cash_tables()
        self._ensure_customer_purchase_table()
        self._load_open_cash_session()
        self.reload_products()
        self.reload_customers()
        self.render_cart()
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

        size_map = self._parse_qty_map(product.get("size_qty_map"))
        color_map = self._parse_qty_map(product.get("color_qty_map"))
        sizes = [k for k, v in size_map.items() if int(v) > 0]
        colors = [k for k, v in color_map.items() if int(v) > 0]

        dlg = QDialog(self)
        dlg.setWindowTitle("Selecionar grade")
        lay = QFormLayout(dlg)
        cb_size = QComboBox()
        cb_color = QComboBox()

        cb_size.addItem("Sem tamanho", "")
        for s in sizes:
            cb_size.addItem(f"{s} ({size_map[s]})", s)

        cb_color.addItem("Sem cor", "")
        for c in colors:
            cb_color.addItem(f"{c} ({color_map[c]})", c)

        lay.addRow("Tamanho:", cb_size)
        lay.addRow("Cor:", cb_color)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)

        if dlg.exec() != QDialog.Accepted:
            return None

        size = cb_size.currentData() or ""
        color = cb_color.currentData() or ""
        if not size and not color:
            QMessageBox.warning(self, "Grade", "Selecione tamanho ou cor para produto com grade.")
            return None
        return size, color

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
        conn.commit()
        conn.close()

    def _ensure_customer_purchase_table(self):
        conn = sqlite3.connect(self._db_path)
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

    def reload_customers(self):
        self.cmb_customer.clear()
        self.cmb_customer.addItem("Consumidor Final", None)
        try:
            conn = sqlite3.connect(self._db_path)
            rows = conn.execute(
                "SELECT id, name FROM people WHERE person_type = 'Cliente' ORDER BY name ASC"
            ).fetchall()
            conn.close()
            for cid, name in rows:
                self.cmb_customer.addItem(f"{name} (#{cid})", int(cid))
        except Exception:
            pass
        self.on_customer_changed()

    def on_customer_changed(self):
        self.current_customer_id = self.cmb_customer.currentData()
        self.lbl_customer_selected.setText(f"Cliente da venda: {self.cmb_customer.currentText()}")

    def open_customers_window(self):
        self.customers_win = CustomersWindow(self.client.base_url)
        self.customers_win.show()

    def _load_open_cash_session(self):
        conn = sqlite3.connect(self._db_path)
        row = conn.execute(
            "SELECT id FROM cash_sessions WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        conn.close()
        self.current_cash_session_id = int(row[0]) if row else None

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
        customer_name = customer_label.split(" (#")[0].strip() if customer_label else "Consumidor Final"
        return customer_id, customer_name or "Consumidor Final"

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
                raise ValueError(f"Cliente do vale #{credit_customer_id} não encontrado no cadastro.")
            if update_combo:
                self.cmb_customer.setCurrentIndex(idx)
            combo_name = self.cmb_customer.itemText(idx).split(" (#")[0].strip()
            resolved_name = credit_customer_name or combo_name
            if update_combo:
                self.lbl_customer_selected.setText(f"Cliente da venda: {resolved_name}")
            return int(credit_customer_id), resolved_name

        if credit_customer_name and credit_customer_name.lower() not in ("consumidor final", "sem cliente definido"):
            for idx in range(self.cmb_customer.count()):
                item_customer_id = self.cmb_customer.itemData(idx)
                item_name = self.cmb_customer.itemText(idx).split(" (#")[0].strip()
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
        totals["all"] = sum(totals.values())
        return totals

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
        QMessageBox.information(self, "Caixa", f"Caixa aberto. Saldo inicial: R$ {opening_cash:,.2f}")

    def close_cash_session(self):
        sess = self._get_current_session()
        if not sess:
            QMessageBox.warning(self, "Caixa", "Não existe caixa aberto.")
            return
        session_id, opened_at, opened_by, opening_cash, cash_sales_total = sess
        operator_name = (opened_by or str(getattr(current_session, "user_name", "") or "")).strip() or "Nao informado"
        sales_totals = self._session_sales_totals(int(session_id), float(cash_sales_total or 0.0))
        cash_sales_total = sales_totals["cash"]
        expected = float(opening_cash or 0) + float(cash_sales_total or 0)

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
        inp_closing = QLineEdit()
        inp_closing.setPlaceholderText("Valor contado em caixa")
        inp_manager = QLineEdit()
        inp_manager.setPlaceholderText("Obrigatório se houver diferença")
        lay.addRow(lbl_operator)
        lay.addRow(lbl_expected)
        lay.addRow(lbl_sales)
        lay.addRow("Valor de fechamento:", inp_closing)
        lay.addRow("ID Gerente:", inp_manager)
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
        manager_id = (inp_manager.text() or "").strip() or None
        has_difference = abs(diff) >= 0.01

        if has_difference and not manager_id:
            QMessageBox.warning(self, "Caixa", "Fechamento com diferença exige ID do gerente.")
            return
        manager_name = ""
        if manager_id:
            try:
                manager_id_int = int(manager_id)
            except Exception:
                QMessageBox.warning(self, "Caixa", "ID de gerente inválido.")
                return
            conn_chk = sqlite3.connect(self._db_path)
            row = conn_chk.execute(
                """
                SELECT id, name
                  FROM people
                 WHERE id = ?
                   AND person_type = 'Funcionário'
                   AND is_manager = 1
                """,
                (manager_id_int,),
            ).fetchone()
            conn_chk.close()
            if not row:
                QMessageBox.warning(self, "Caixa", "ID informado não é de um gerente cadastrado.")
                return
            manager_name = row[1] or ""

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

    def _add_to_cart(self, product_id: int, name: str, qty: int, unit_price: float, size: str = "", color: str = ""):
        if qty <= 0:
            return
        item_label = name
        if size or color:
            item_label = f"{name} [{size or '-'} / {color or '-'}]"

        # soma se já existir no carrinho
        for it in self.cart:
            if it["product_id"] == product_id and (it.get("size") or "") == (size or "") and (it.get("color") or "") == (color or ""):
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
        self.sp_installments.setEnabled(is_carne)
        self.sp_interest.setEnabled(is_carne)
        if not is_carne:
            self.sp_installments.setValue(1)
            self.sp_interest.setValue(0.0)
        if self.cmb_payment.currentText() != "Vale Crédito":
            self._selected_credit = None
            self.lbl_credit_selected.setText("Vale crédito: nenhum")
        self.update_totals()

    def update_totals(self):
        total_base = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
        self.lbl_total_value.setText(f"Total da venda: R$ {total_base:,.2f}")

        if self.cmb_payment.currentText() == "Carnê":
            juros = float(self.sp_interest.value()) / 100.0
            parcelas = int(self.sp_installments.value())
            total_com_juros = total_base * (1.0 + juros)
            valor_parcela = total_com_juros / parcelas if parcelas > 0 else total_com_juros
        else:
            parcelas = 1
            total_com_juros = total_base
            valor_parcela = total_base

        self.lbl_total_with_interest.setText(f"Total com juros: R$ {total_com_juros:,.2f}")
        self.lbl_installment_value.setText(f"Valor da parcela: R$ {valor_parcela:,.2f} ({parcelas}x)")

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
        ed_code = QLineEdit()
        ed_code.setPlaceholderText("Bipe/digite o código do vale")
        lbl_info = QLabel("Informe o código do vale crédito ou vale presente.")
        lay.addRow("Código:", ed_code)
        lay.addRow(lbl_info)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)
        ed_code.returnPressed.connect(dlg.accept)

        if dlg.exec() != QDialog.Accepted:
            return False
        credit = self._find_credit(ed_code.text())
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
            f"Vale crédito: {credit['code']} | saldo R$ {credit['balance']:,.2f}{customer_part}"
        )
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
        customer_name = cmb_customer.currentText().split(" (#")[0].strip() if customer_id is not None else ""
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
        dlg.setWindowTitle("Troca / Devolução com vale crédito")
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
        lbl_credit = QLabel("Crédito: R$ 0,00")

        for sale in sales:
            sale_id = int(sale.get("id", 0) or 0)
            label = f"#{sale_id} - {str(sale.get('created_at') or '')[:16]} - R$ {float(sale.get('total', 0.0) or 0.0):,.2f}"
            cmb_sale.addItem(label, sale_id)

        def item_label(item: dict) -> str:
            product_name = item.get("product_name") or f"Produto #{item.get('product_id')}"
            size = item.get("size") or ""
            color = item.get("color") or ""
            grade = f" [{size or '-'} / {color or '-'}]" if size or color else ""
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
            lbl_credit.setText(f"Crédito: R$ {value:,.2f} | Itens selecionados: {count}")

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
        lay.addRow("Cliente crédito:", cmb_customer)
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
        value = sum(line_value for _, _, line_value in selected_items)
        customer_id = cmb_customer.currentData()
        customer_name = cmb_customer.currentText().split(" (#")[0].strip() if customer_id is not None else "Consumidor Final"
        reason = ed_reason.text().strip() or "Devolução de mercadoria"

        try:
            for item, qty, _line_value in selected_items:
                self.client.adjust_stock(
                    int(item.get("product_id")),
                    int(qty),
                    f"{reason} - venda #{sale_id} - item #{int(item.get('id'))}",
                )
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
                        (sale_id, sale_item_id, product_id, qty, value, credit_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sale_id,
                        int(item.get("id")),
                        int(item.get("product_id")),
                        int(qty),
                        float(line_value),
                        int(credit["id"]),
                        credit["created_at"],
                    ),
                )
            conn.commit()
            conn.close()
            self.reload_products()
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
            QMessageBox.information(
                self,
                "Troca/Devolução",
                f"{len(selected_items)} item(ns) devolvido(s) ao estoque.\nCrédito gerado: {credit['code']}",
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
                    "color": (it.get("color") or None),
                }
                for it in self.cart
            ]
            payment_method = self._payment_method_code()
            installments = int(self.sp_installments.value()) if payment_method == "carne" else 1
            interest_rate = float(self.sp_interest.value()) if payment_method == "carne" else 0.0
            total_base_preview = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
            total_preview = total_base_preview * (1.0 + (interest_rate / 100.0))
            customer_id, customer_name = self._selected_customer_from_combo()
            credit_context: dict | None = None

            if payment_method == "credit":
                installments = 1
                interest_rate = 0.0
                total_preview = total_base_preview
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
            total_juros = total_base * (1.0 + (interest_rate / 100.0))
            valor_parcela = total_juros / installments if installments > 0 else total_juros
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
            for it in items:
                product_name = ""
                unit_price = 0.0
                for p in self.all_products:
                    if int(p.get("id", -1)) == int(it["product_id"]):
                        product_name = p.get("name") or ""
                        unit_price = float(p.get("price", 0.0) or 0.0)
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
                        int(it["product_id"]),
                        product_name,
                        int(it["qty"]),
                        float(unit_price) * int(it["qty"]),
                        now_iso,
                    ),
                )
            conn.commit()
            conn.close()

            if self.bus:
                # estoque mudou e relatórios/dashboard dependem disso
                if hasattr(self.bus, "emit"):
                    self.bus.emit("stock_changed")
                    self.bus.emit("sale_finalized", res)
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
                customer_phone=customer_details.get("phone"),
                columns=COUPON_COLUMNS,
                credit_code=credit_context["code"] if credit_context else None,
                credit_used=credit_context["applied"] if credit_context else None,
                extra_payment_method=credit_context["complement_payment"] if credit_context else None,
                extra_payment_value=credit_context["complement"] if credit_context else None,
                credit_change_code=change_credit["code"] if change_credit else None,
                credit_change_value=change_credit["balance"] if change_credit else None,
            )
            self._last_coupon_qr_payload = coupon_qr_payload

            msg = f"Venda #{sale_id} registrada com sucesso!"
            msg += f"\nCliente: {customer_name}"
            if payment_method == "credit" and credit_context:
                msg += f"\nVale usado: {credit_context['code']} | R$ {credit_context['applied']:,.2f}"
                if credit_context["complement"] >= 0.01 and credit_context["complement_payment"]:
                    label = self._payment_label_from_code(credit_context["complement_payment"])
                    msg += f"\nDiferença: R$ {credit_context['complement']:,.2f} em {label}"
                if change_credit:
                    msg += f"\nNovo vale do saldo: {change_credit['code']} | R$ {change_credit['balance']:,.2f}"
            elif payment_method == "carne":
                msg += f"\nCarnê: {installments}x de R$ {valor_parcela:,.2f} | Juros: {interest_rate:.2f}%"
            ask_print = QMessageBox(self)
            ask_print.setWindowTitle("Venda finalizada")
            ask_print.setText(f"{msg}\n\nDeseja imprimir o cupom agora?")
            btn_confirm = ask_print.addButton("Confirmar impressão", QMessageBox.AcceptRole)
            ask_print.addButton("Cancelar impressão", QMessageBox.RejectRole)
            ask_print.setDefaultButton(None)
            ask_print.exec()
            if ask_print.clickedButton() == btn_confirm:
                self.print_last_coupon()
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
            self._selected_credit = None
            self.lbl_credit_selected.setText("Vale crédito: nenhum")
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
