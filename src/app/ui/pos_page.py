from __future__ import annotations
import sqlite3
from datetime import datetime
from pathlib import Path
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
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
from app.core.config import settings
from app.core.printer import gerar_recibo_texto
from app.ui.manual_purchase_page import ManualPurchasePage
from app.ui.customers_window import CustomersWindow
from app.ui.sale_exchange_dialog import SaleExchangeDialog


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
        self.cmb_payment.addItems(["Dinheiro", "Pix", "Cartão", "Carnê"])
        self.cmb_payment.currentTextChanged.connect(self.on_payment_changed)
        row_payment.addWidget(self.cmb_payment)
        finance_box.addLayout(row_payment)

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
        btn_exchange = QPushButton("Troca de mercadoria")
        btn_exchange.clicked.connect(self.open_exchange_dialog)
        row_actions.addWidget(btn_open_cash)
        row_actions.addWidget(btn_close_cash)
        row_actions.addWidget(btn_remove)
        row_actions.addWidget(btn_clear)
        row_actions.addWidget(btn_expense)
        row_actions.addWidget(btn_exchange)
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
            "SELECT id, opening_cash, cash_sales_total FROM cash_sessions WHERE id = ?",
            (self.current_cash_session_id,),
        ).fetchone()
        conn.close()
        return row

    def open_cash_session(self):
        if self.current_cash_session_id is not None:
            QMessageBox.warning(self, "Caixa", "Já existe caixa aberto.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Abertura de Caixa")
        lay = QFormLayout(dlg)
        inp_operator = QLineEdit()
        inp_operator.setPlaceholderText("Operador")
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
            (datetime.now().isoformat(), inp_operator.text().strip() or None, opening_cash),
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
        _, opening_cash, cash_sales_total = sess
        expected = float(opening_cash or 0) + float(cash_sales_total or 0)

        dlg = QDialog(self)
        dlg.setWindowTitle("Fechamento de Caixa")
        lay = QFormLayout(dlg)
        lbl_expected = QLabel(f"Saldo esperado (dinheiro): R$ {expected:,.2f}")
        inp_closing = QLineEdit()
        inp_closing.setPlaceholderText("Valor contado em caixa")
        inp_manager = QLineEdit()
        inp_manager.setPlaceholderText("Obrigatório se fechar negativo")
        lay.addRow(lbl_expected)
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

        if diff < 0 and not manager_id:
            QMessageBox.warning(self, "Caixa", "Fechamento negativo exige ID do gerente.")
            return
        if diff < 0 and manager_id:
            try:
                manager_id_int = int(manager_id)
            except Exception:
                QMessageBox.warning(self, "Caixa", "ID de gerente inválido.")
                return
            conn_chk = sqlite3.connect(self._db_path)
            row = conn_chk.execute(
                """
                SELECT id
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

        conn = sqlite3.connect(self._db_path)
        conn.execute(
            """
            UPDATE cash_sessions
               SET closed_at = ?, closing_cash = ?, expected_cash = ?, diff_value = ?, manager_id = ?
             WHERE id = ?
            """,
            (datetime.now().isoformat(), closing, expected, diff, manager_id, self.current_cash_session_id),
        )
        conn.commit()
        conn.close()
        self.current_cash_session_id = None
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
    def add_by_barcode(self):
        code = (self.ed_barcode.text() or "").strip()
        if not code:
            return

        target = None
        for p in self.all_products:
            b = (p.get("barcode") or "").strip()
            s = (p.get("sku") or "").strip()
            if b == code or s == code:
                target = p
                break

        if not target:
            QMessageBox.warning(self, "Código de barras", f"Código não encontrado: {code}")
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
        mapping = {"Dinheiro": "cash", "Pix": "pix", "Cartão": "card", "Carnê": "carne"}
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
            res = self.client.exchange_sale_item(**data)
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

            res = self.client.create_sale(
                items=items,
                payment_method=payment_method,
                installments=installments,
                interest_rate=interest_rate,
            )

            total_base = sum(float(it.get("unit_price", 0.0)) * int(it.get("qty", 0)) for it in self.cart)
            total_juros = total_base * (1.0 + (interest_rate / 100.0))
            valor_parcela = total_juros / installments if installments > 0 else total_juros
            customer_id = self.cmb_customer.currentData()
            customer_label = self.cmb_customer.currentText()
            customer_name = customer_label.split(" (#")[0].strip() if customer_label else "Consumidor Final"

            self.cart.clear()
            self.render_cart()
            self.reload_products()

            if payment_method == "cash" and self.current_cash_session_id is not None:
                conn = sqlite3.connect(self._db_path)
                conn.execute(
                    """
                    UPDATE cash_sessions
                       SET cash_sales_total = COALESCE(cash_sales_total, 0) + ?
                     WHERE id = ?
                    """,
                    (float(total_base), self.current_cash_session_id),
                )
                conn.commit()
                conn.close()

            conn = sqlite3.connect(self._db_path)
            now_iso = datetime.now().isoformat()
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
                        int(res["id"]),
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
                    "name": it.get("name") or "",
                    "qty": int(it.get("qty", 0)),
                    "price": float(it.get("unit_price", 0.0) or 0.0),
                }
                for it in cart_snapshot
            ]
            self._last_coupon_text = gerar_recibo_texto(
                int(res["id"]),
                cupom_itens,
                float(total_juros),
                payment_method=payment_method,
                installments=installments if payment_method == "carne" else None,
                installment_value=valor_parcela if payment_method == "carne" else None,
                interest_rate=interest_rate if payment_method == "carne" else None,
                customer_name=customer_name,
                sale_datetime=now_iso,
            )

            msg = f"Venda #{res['id']} registrada com sucesso!"
            msg += f"\nCliente: {customer_name}"
            if payment_method == "carne":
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
            self.search.setFocus()
        except Exception as e:
            QMessageBox.critical(self, "Erro ao finalizar venda", self._friendly_error(e))

    def print_last_coupon(self):
        if not self._last_coupon_text:
            QMessageBox.information(self, "Cupom", "Nenhuma venda finalizada para imprimir.")
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("Confirmar impressão")
        confirm.setText("Confirma envio do cupom para impressão?")
        btn_confirm = confirm.addButton("Confirmar impressão", QMessageBox.AcceptRole)
        confirm.addButton("Cancelar impressão", QMessageBox.RejectRole)
        confirm.setDefaultButton(None)
        confirm.exec()
        if confirm.clickedButton() != btn_confirm:
            return
        try:
            out_dir = Path(settings.backup_dir) / "cupons"
            out_dir.mkdir(parents=True, exist_ok=True)
            file_path = out_dir / f"cupom_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            file_path.write_text(self._last_coupon_text, encoding="utf-8")
            try:
                os.startfile(str(file_path), "print")
            except Exception:
                os.startfile(str(file_path))
            QMessageBox.information(self, "Cupom", f"Cupom enviado/imagem aberta: {file_path}")
        except Exception as e:
            QMessageBox.critical(self, "Cupom", f"Falha ao imprimir cupom: {e}")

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
