import calendar
import sqlite3
from datetime import date, datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QTabWidget, QMessageBox, QAbstractItemView, QComboBox, QInputDialog,
    QLineEdit,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QPainter
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter, QPrinterInfo

from app.clients.api_client import ApiClient
from app.core.auth import current_session
from app.core.config import settings
from app.core.printer import gerar_comprovante_pagamento_carne_texto

COUPON_COLUMNS = 48


def _money(value: float) -> str:
    return f"R$ {float(value or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


class FinancePage(QWidget):
    """Financeiro com giro de estoque e relatório de inadimplência."""

    def __init__(self, api_base_url: str, bus=None):
        super().__init__()
        self.bus = bus
        self.client = ApiClient(api_base_url)
        self._db_path = settings.db_file_path
        self._refresh_pending = False
        self._ensure_financial_receivables_table()
        self.init_ui()
        self.connect_events()
        self.refresh_all()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        header_row = QHBoxLayout()
        title = QLabel("FINANCEIRO - LUCRO, GIRO, INADIMPLÊNCIA E RECEBÍVEIS")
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
        self.card_closed_month_profit = self.create_card("Lucro Mês Fechado", "R$ 0,00", "#16a34a")
        kpi_row.addWidget(self.card_total_products, 1)
        kpi_row.addWidget(self.card_total_stock, 1)
        kpi_row.addWidget(self.card_low_stock, 1)
        kpi_row.addWidget(self.card_closed_month_profit, 1)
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
        self.tab_profit = QWidget()
        self.setup_profit_tab()
        self.tabs.addTab(self.tab_profit, "💰 Lucro mensal")
        self.tab_delinquency = QWidget()
        self.setup_delinquency_tab()
        self.tabs.addTab(self.tab_delinquency, "⚠️ Inadimplência")
        layout.addWidget(self.tabs)

    def connect_events(self):
        if not self.bus:
            return
        if hasattr(self.bus, "stock_changed"):
            self.bus.stock_changed.connect(self.schedule_refresh)
        if hasattr(self.bus, "products_changed"):
            self.bus.products_changed.connect(self.schedule_refresh)
        if hasattr(self.bus, "sale_completed"):
            self.bus.sale_completed.connect(lambda *_args: self.schedule_refresh())
        if hasattr(self.bus, "subscribe"):
            self.bus.subscribe("stock_changed", lambda *_args, **_kwargs: self.schedule_refresh())
            self.bus.subscribe("products_changed", lambda *_args, **_kwargs: self.schedule_refresh())
            self.bus.subscribe("sale_finalized", lambda *_args, **_kwargs: self.schedule_refresh())

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_refresh()

    def schedule_refresh(self):
        if self._refresh_pending:
            return
        self._refresh_pending = True
        QTimer.singleShot(0, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._refresh_pending = False
        self.refresh_all()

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
            UPDATE financial_receivables
               SET remaining_amount = COALESCE(NULLIF(remaining_amount, 0), amount)
             WHERE LOWER(COALESCE(status, 'open')) NOT IN (
                'paid', 'paga', 'pago', 'recebida', 'recebido', 'received',
                'baixada', 'baixado', 'quitada', 'quitado', 'liquidada', 'liquidado'
             )
            """
        )
        conn.execute(
            """
            UPDATE financial_receivables
               SET remaining_amount = 0,
                   paid_amount = CASE WHEN COALESCE(paid_amount, 0) <= 0 THEN amount ELSE paid_amount END
             WHERE LOWER(COALESCE(status, '')) IN (
                'paid', 'paga', 'pago', 'recebida', 'recebido', 'received',
                'baixada', 'baixado', 'quitada', 'quitado', 'liquidada', 'liquidado'
             )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_financial_receivables_sale_installment
            ON financial_receivables (sale_id, installment_no)
            WHERE sale_id IS NOT NULL
            """
        )
        conn.commit()
        conn.close()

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

    @staticmethod
    def _safe_float(value, default: float = 0.0) -> float:
        try:
            return float(value if value is not None else default)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_datetime(raw) -> datetime | None:
        if isinstance(raw, datetime):
            return raw.replace(tzinfo=None)
        if isinstance(raw, date):
            return datetime.combine(raw, datetime.min.time())

        text = str(raw or "").strip()
        if not text:
            return None

        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            pass

        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
            try:
                return datetime.strptime(text[:19], fmt)
            except ValueError:
                continue
        return None

    @staticmethod
    def _add_months(value: datetime, months: int) -> datetime:
        month_index = value.month - 1 + int(months)
        year = value.year + month_index // 12
        month = month_index % 12 + 1
        day = min(value.day, calendar.monthrange(year, month)[1])
        return value.replace(year=year, month=month, day=day)

    def _sale_total_for_receivable(self, conn: sqlite3.Connection, sale_id: int, total, total_value) -> float:
        total_amount = self._safe_float(total)
        if total_amount > 0:
            return total_amount

        total_amount = self._safe_float(total_value)
        if total_amount > 0:
            return total_amount

        item_cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(sale_items)").fetchall()}
        unit_expr = "COALESCE(NULLIF(si.unit_price, 0), p.price, 0)" if "unit_price" in item_cols else "COALESCE(p.price, 0)"
        row = conn.execute(
            f"""
            SELECT COALESCE(SUM(si.qty * {unit_expr}), 0)
              FROM sale_items si
              LEFT JOIN products p ON p.id = si.product_id
             WHERE si.sale_id = ?
            """,
            (int(sale_id),),
        ).fetchone()
        return self._safe_float(row[0] if row else 0.0)

    def _sync_missing_carne_receivables(self):
        self._ensure_financial_receivables_table()
        conn = sqlite3.connect(self._db_path)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
            if "sales" not in tables:
                return

            sales_cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(sales)").fetchall()}
            total_value_expr = "total_value" if "total_value" in sales_cols else "NULL AS total_value"
            rows = conn.execute(
                f"""
                SELECT id, created_at, total, {total_value_expr}
                  FROM sales
                 WHERE LOWER(COALESCE(payment_method, '')) = 'carne'
                 ORDER BY id ASC
                """
            ).fetchall()

            inserted = 0
            for sale_id, created_raw, total, total_value in rows:
                exists = conn.execute(
                    "SELECT 1 FROM financial_receivables WHERE sale_id = ? LIMIT 1",
                    (int(sale_id),),
                ).fetchone()
                if exists:
                    continue

                customer_id = None
                customer_name = "Consumidor Final"
                if "customer_purchases" in tables:
                    customer_row = conn.execute(
                        """
                        SELECT customer_id, customer_name
                          FROM customer_purchases
                         WHERE sale_id = ?
                           AND TRIM(COALESCE(customer_name, '')) <> ''
                         ORDER BY CASE WHEN customer_name = 'Consumidor Final' THEN 1 ELSE 0 END, id ASC
                         LIMIT 1
                        """,
                        (int(sale_id),),
                    ).fetchone()
                    if customer_row:
                        customer_id = customer_row[0]
                        customer_name = customer_row[1] or customer_name

                total_amount = self._sale_total_for_receivable(conn, int(sale_id), total, total_value)
                if total_amount <= 0:
                    continue

                created_at = self._parse_datetime(created_raw) or datetime.now()
                # Backfill legado: preserva a regra atual do PDV, primeira parcela 1 mês após a venda.
                due_date = self._add_months(created_at, 1).date().isoformat()
                conn.execute(
                    """
                    INSERT OR IGNORE INTO financial_receivables (
                        sale_id, customer_id, customer_name, installment_no, installment_count,
                        due_date, amount, status, payment_method, notes, created_at
                    )
                    VALUES (?, ?, ?, 1, 1, ?, ?, 'open', 'carne', ?, ?)
                    """,
                    (
                        int(sale_id),
                        int(customer_id) if customer_id is not None else None,
                        customer_name,
                        due_date,
                        round(total_amount, 2),
                        f"Carnê venda #{sale_id} importado do histórico",
                        created_at.isoformat(),
                    ),
                )
                inserted += 1

            if inserted:
                conn.commit()
        finally:
            conn.close()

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

    @staticmethod
    def _month_label(year: int, month: int) -> str:
        month_names = [
            "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
        ]
        return f"{month_names[month - 1]}/{year}"

    @staticmethod
    def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
        start = datetime(year, month, 1)
        if month == 12:
            end = datetime(year + 1, 1, 1)
        else:
            end = datetime(year, month + 1, 1)
        return start, end

    def _closed_month_options(self, months_back: int = 18) -> list[tuple[str, int, int]]:
        today = date.today()
        year = today.year
        month = today.month - 1
        if month == 0:
            month = 12
            year -= 1

        options: list[tuple[str, int, int]] = []
        for _ in range(max(1, months_back)):
            options.append((self._month_label(year, month), year, month))
            month -= 1
            if month == 0:
                month = 12
                year -= 1
        return options

    def setup_profit_tab(self):
        lay = QVBoxLayout(self.tab_profit)
        lay.setSpacing(10)

        controls = QHBoxLayout()
        title = QLabel("Visão de lucro por mês fechado")
        title.setStyleSheet("color: #16a34a; font-size: 16px; font-weight: bold;")
        controls.addWidget(title)
        controls.addStretch()
        controls.addWidget(QLabel("Mês fechado:"))
        self.cmb_profit_month = QComboBox()
        for label, year, month in self._closed_month_options():
            self.cmb_profit_month.addItem(label, (year, month))
        self.cmb_profit_month.currentIndexChanged.connect(lambda *_: self.refresh_profit())
        controls.addWidget(self.cmb_profit_month)
        lay.addLayout(controls)

        info = QLabel(
            "Lucro bruto = receita dos itens vendidos - custo cadastrado do produto. "
            "O relatório usa somente meses já encerrados."
        )
        info.setStyleSheet("color: #6b7280; font-weight: bold;")
        info.setWordWrap(True)
        lay.addWidget(info)

        kpi_row = QHBoxLayout()
        self.card_profit_revenue = self.create_card("Receita do mês", "R$ 0,00", "#2563eb")
        self.card_profit_cost = self.create_card("Custo vendido", "R$ 0,00", "#f97316")
        self.card_profit_gross = self.create_card("Lucro bruto", "R$ 0,00", "#16a34a")
        self.card_profit_margin = self.create_card("Margem bruta", "0,00%", "#7c3aed")
        self.card_profit_sales = self.create_card("Vendas no mês", "0", "#0f766e")
        for card in (
            self.card_profit_revenue,
            self.card_profit_cost,
            self.card_profit_gross,
            self.card_profit_margin,
            self.card_profit_sales,
        ):
            kpi_row.addWidget(card, 1)
        lay.addLayout(kpi_row)

        lay.addWidget(QLabel("🏆 Produtos mais vendidos no mês fechado"))
        self.table_month_top_sellers = QTableWidget(0, 8)
        self.table_month_top_sellers.setHorizontalHeaderLabels(
            ["Produto", "SKU", "Qtd", "Receita", "Custo", "Lucro", "Margem", "Estoque"]
        )
        self.table_month_top_sellers.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_month_top_sellers.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 8):
            self.table_month_top_sellers.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        lay.addWidget(self.table_month_top_sellers)

    def setup_delinquency_tab(self):
        lay = QVBoxLayout(self.tab_delinquency)
        lay.setSpacing(10)

        info = QLabel("Parcelas de carnê em aberto. Os indicadores consideram apenas títulos vencidos.")
        info.setStyleSheet("color: #6b7280; font-weight: bold;")
        lay.addWidget(info)

        kpi_row = QHBoxLayout()
        self.card_overdue_amount = self.create_card("Total vencido", "R$ 0,00", "#ef4444")
        self.card_overdue_customers = self.create_card("Clientes inadimplentes", "0", "#f97316")
        self.card_overdue_titles = self.create_card("Títulos vencidos", "0", "#eab308")
        self.card_max_delay = self.create_card("Maior atraso", "0 dias", "#7c3aed")
        kpi_row.addWidget(self.card_overdue_amount, 1)
        kpi_row.addWidget(self.card_overdue_customers, 1)
        kpi_row.addWidget(self.card_overdue_titles, 1)
        kpi_row.addWidget(self.card_max_delay, 1)
        lay.addLayout(kpi_row)

        actions = QHBoxLayout()
        actions.addWidget(QLabel("Consultar cliente:"))
        self.ed_carne_customer_filter = QLineEdit()
        self.ed_carne_customer_filter.setPlaceholderText("Digite nome do cliente")
        self.ed_carne_customer_filter.textChanged.connect(self.refresh_delinquency)
        actions.addWidget(self.ed_carne_customer_filter, 1)
        self.btn_clear_customer_filter = QPushButton("Limpar consulta")
        self.btn_clear_customer_filter.clicked.connect(self.ed_carne_customer_filter.clear)
        actions.addWidget(self.btn_clear_customer_filter)
        self.btn_mark_received = QPushButton("Registrar recebimento da parcela")
        self.btn_mark_received.clicked.connect(self.mark_selected_receivable_paid)
        actions.addWidget(self.btn_mark_received)
        lay.addLayout(actions)

        self.lbl_customer_query_summary = QLabel("Consulta: todos os clientes")
        self.lbl_customer_query_summary.setStyleSheet("color: #374151; font-weight: bold;")
        lay.addWidget(self.lbl_customer_query_summary)

        self.table_delinquency = QTableWidget(0, 9)
        self.table_delinquency.setHorizontalHeaderLabels(
            ["ID", "Cliente", "Venda", "Parcela", "Vencimento", "Dias atraso", "Valor", "Status", "Observação"]
        )
        self.table_delinquency.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_delinquency.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_delinquency.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table_delinquency.horizontalHeader().setSectionResizeMode(8, QHeaderView.Stretch)
        self.table_delinquency.verticalHeader().setVisible(False)
        lay.addWidget(self.table_delinquency)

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

    def _open_carne_receivables(self) -> list[dict]:
        self._sync_missing_carne_receivables()
        today = date.today()
        conn = sqlite3.connect(self._db_path)
        try:
            rows = conn.execute(
                """
                SELECT id, sale_id, customer_name, installment_no, installment_count,
                       due_date, amount, status, notes,
                       COALESCE(remaining_amount, amount) AS remaining_amount
                  FROM financial_receivables
                 WHERE LOWER(COALESCE(status, 'open')) NOT IN (
                    'paid', 'paga', 'pago', 'recebida', 'recebido', 'received',
                    'baixada', 'baixado', 'quitada', 'quitado', 'liquidada', 'liquidado',
                    'canceled', 'cancelada', 'cancelado'
                 )
                   AND LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                   AND COALESCE(remaining_amount, amount, 0) > 0
                 ORDER BY due_date ASC, LOWER(customer_name) ASC
                """
            ).fetchall()
        finally:
            conn.close()

        out: list[dict] = []
        for row in rows:
            due = self._parse_due_date(row[5])
            days_overdue = max(0, (today - due).days) if due and due < today else 0
            out.append(
                {
                    "id": int(row[0]),
                    "sale_id": row[1],
                    "customer_name": row[2] or "Consumidor Final",
                    "installment_no": int(row[3] or 1),
                    "installment_count": int(row[4] or 1),
                    "due_date": due,
                    "days_overdue": days_overdue,
                    "amount": float(row[9] if row[9] is not None else (row[6] or 0.0)),
                    "original_amount": float(row[6] or 0.0),
                    "status": row[7] or "open",
                    "notes": row[8] or "",
                }
            )
        return out

    def _overdue_receivables(self) -> list[dict]:
        return [row for row in self._open_carne_receivables() if int(row.get("days_overdue", 0) or 0) > 0]

    def refresh_delinquency(self):
        rows = self._open_carne_receivables()
        filter_text = ""
        if hasattr(self, "ed_carne_customer_filter"):
            filter_text = self.ed_carne_customer_filter.text().strip().casefold()
        filtered_rows = [
            row for row in rows
            if not filter_text or filter_text in str(row.get("customer_name") or "").casefold()
        ]
        overdue_rows = [row for row in rows if int(row["days_overdue"] or 0) > 0]
        overdue_total = sum(float(row["amount"]) for row in overdue_rows)
        overdue_customers = len({str(row["customer_name"]).strip().lower() for row in overdue_rows if row["customer_name"]})
        max_delay = max((int(row["days_overdue"]) for row in overdue_rows), default=0)

        self.card_overdue_amount.findChild(QLabel, "CardValue").setText(_money(overdue_total))
        self.card_overdue_customers.findChild(QLabel, "CardValue").setText(str(overdue_customers))
        self.card_overdue_titles.findChild(QLabel, "CardValue").setText(str(len(overdue_rows)))
        self.card_max_delay.findChild(QLabel, "CardValue").setText(f"{max_delay} dia(s)")

        if hasattr(self, "lbl_customer_query_summary"):
            query_total = sum(float(row["amount"]) for row in filtered_rows)
            query_overdue = sum(1 for row in filtered_rows if int(row["days_overdue"] or 0) > 0)
            if filter_text:
                customers = len({str(row["customer_name"]).strip().casefold() for row in filtered_rows})
                self.lbl_customer_query_summary.setText(
                    f"Consulta: {len(filtered_rows)} parcela(s) em aberto | "
                    f"{query_overdue} vencida(s) | {customers} cliente(s) | Total {_money(query_total)}"
                )
            else:
                self.lbl_customer_query_summary.setText("Consulta: todos os clientes")

        self.table_delinquency.setRowCount(0)
        for item in filtered_rows:
            r = self.table_delinquency.rowCount()
            self.table_delinquency.insertRow(r)
            values = [
                str(item["id"]),
                item["customer_name"],
                f"#{item['sale_id']}" if item["sale_id"] else "-",
                f"{item['installment_no']}/{item['installment_count']}",
                item["due_date"].strftime("%d/%m/%Y"),
                str(item["days_overdue"]) if int(item["days_overdue"] or 0) > 0 else "-",
                _money(item["amount"]),
                (
                    "Vencida"
                    if int(item["days_overdue"] or 0) > 0
                    else ("Parcial" if str(item["status"]).lower() == "partial" else "A vencer")
                ),
                item["notes"],
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col in (0, 3, 5):
                    cell.setTextAlignment(Qt.AlignCenter)
                if col == 6:
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_delinquency.setItem(r, col, cell)

    def _remaining_carne_for_customer(
        self,
        conn: sqlite3.Connection,
        *,
        customer_id,
        customer_name: str,
    ) -> dict:
        paid_statuses = (
            "'paid', 'paga', 'pago', 'recebida', 'recebido', 'received', "
            "'baixada', 'baixado', 'quitada', 'quitado', 'liquidada', 'liquidado', "
            "'canceled', 'cancelada', 'cancelado'"
        )
        if customer_id is not None:
            row = conn.execute(
                f"""
                SELECT COUNT(*), COALESCE(SUM(COALESCE(remaining_amount, amount)), 0)
                  FROM financial_receivables
                 WHERE customer_id = ?
                   AND LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                   AND LOWER(COALESCE(status, 'open')) NOT IN ({paid_statuses})
                   AND COALESCE(remaining_amount, amount, 0) > 0
                """,
                (int(customer_id),),
            ).fetchone()
        else:
            row = conn.execute(
                f"""
                SELECT COUNT(*), COALESCE(SUM(COALESCE(remaining_amount, amount)), 0)
                  FROM financial_receivables
                 WHERE LOWER(TRIM(COALESCE(customer_name, ''))) = LOWER(TRIM(?))
                   AND LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                   AND LOWER(COALESCE(status, 'open')) NOT IN ({paid_statuses})
                   AND COALESCE(remaining_amount, amount, 0) > 0
                """,
                (customer_name or "Consumidor Final",),
            ).fetchone()
        return {
            "installments": int((row or [0, 0])[0] or 0),
            "value": float((row or [0, 0])[1] or 0.0),
        }

    def _draw_text_receipt(self, printer: QPrinter, text: str):
        painter = QPainter(printer)
        try:
            font = QFont("Consolas")
            font.setPointSize(9)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            margin = 20
            y = margin + metrics.ascent()
            line_height = metrics.lineSpacing()
            for line in str(text or "").splitlines():
                painter.drawText(margin, y, line)
                y += line_height
        finally:
            painter.end()

    def _print_carne_payment_receipt(self, text: str):
        out_dir = Path(settings.backup_dir) / "cupons"
        out_dir.mkdir(parents=True, exist_ok=True)
        file_path = out_dir / f"pagamento_carne_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        file_path.write_text(text, encoding="utf-8")

        if not QPrinterInfo.availablePrinters():
            QMessageBox.warning(
                self,
                "Comprovante carnê",
                f"Nenhuma impressora instalada foi encontrada.\nArquivo salvo: {file_path}",
            )
            return

        printer = QPrinter(QPrinter.HighResolution)
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle("Imprimir comprovante de pagamento do carnê")
        preview.resize(900, 700)
        preview.paintRequested.connect(lambda p: self._draw_text_receipt(p, text))
        preview.exec()

    def mark_selected_receivable_paid(self):
        row = self.table_delinquency.currentRow()
        if row < 0 or not self.table_delinquency.item(row, 0):
            QMessageBox.warning(self, "Inadimplência", "Selecione um título vencido para baixar.")
            return

        receivable_id = int(self.table_delinquency.item(row, 0).text())
        customer = self.table_delinquency.item(row, 1).text()
        amount_text = self.table_delinquency.item(row, 6).text()
        pending_amount = self._safe_float(
            amount_text.replace("R$", "").replace(".", "").replace(",", ".").strip()
        )
        paid_value, ok = QInputDialog.getDouble(
            self,
            "Valor recebido",
            f"Informe o valor pago por {customer}:",
            pending_amount,
            0.01,
            max(0.01, pending_amount),
            2,
        )
        if not ok:
            return
        paid_value = round(float(paid_value or 0.0), 2)
        if paid_value <= 0:
            QMessageBox.warning(self, "Baixa de carnê", "O valor pago deve ser maior que zero.")
            return
        if paid_value > pending_amount:
            QMessageBox.warning(self, "Baixa de carnê", "O valor pago não pode ser maior que o saldo pendente.")
            return

        if QMessageBox.question(
            self,
            "Confirmar recebimento",
            f"Confirmar baixa?\n\nCliente: {customer}\nSaldo: {amount_text}\nValor pago: {_money(paid_value)}",
        ) != QMessageBox.Yes:
            return

        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute("BEGIN")
            db_row = conn.execute(
                """
                SELECT id, sale_id, customer_id, customer_name, installment_no, installment_count,
                       amount, COALESCE(paid_amount, 0), COALESCE(remaining_amount, amount), status
                  FROM financial_receivables
                 WHERE id = ?
                """,
                (receivable_id,),
            ).fetchone()
            if not db_row:
                raise ValueError("Parcela não encontrada.")

            status = str(db_row[9] or "open").strip().lower()
            if status in {
                "paid", "paga", "pago", "recebida", "recebido", "received",
                "baixada", "baixado", "quitada", "quitado", "liquidada", "liquidado",
            }:
                raise ValueError("Esta parcela já está quitada.")

            current_remaining = round(float(db_row[8] or 0.0), 2)
            if paid_value > current_remaining:
                raise ValueError("O valor pago ficou maior que o saldo pendente. Atualize a tela e tente novamente.")

            total_paid = round(float(db_row[7] or 0.0) + paid_value, 2)
            new_remaining = round(current_remaining - paid_value, 2)
            new_status = "paid" if new_remaining <= 0 else "partial"
            paid_at = datetime.now().isoformat()
            paid_by = str(getattr(current_session, "user_name", "") or "").strip() or None

            conn.execute(
                """
                UPDATE financial_receivables
                   SET status = ?,
                       paid_amount = ?,
                       remaining_amount = ?,
                       paid_at = ?,
                       paid_by = ?
                 WHERE id = ?
                """,
                (new_status, total_paid, max(0.0, new_remaining), paid_at, paid_by, receivable_id),
            )

            session_row = conn.execute(
                """
                SELECT id
                  FROM cash_sessions
                 WHERE closed_at IS NULL
                 ORDER BY id DESC
                 LIMIT 1
                """
            ).fetchone()
            session_id = int(session_row[0]) if session_row else None
            if session_id is not None:
                conn.execute(
                    """
                    UPDATE cash_sessions
                       SET cash_sales_total = COALESCE(cash_sales_total, 0) + ?
                     WHERE id = ?
                    """,
                    (paid_value, session_id),
                )
            conn.execute(
                """
                INSERT INTO cash_movements (session_id, type, value, reason, timestamp)
                VALUES (?, 'entrada', ?, ?, ?)
                """,
                (
                    session_id,
                    paid_value,
                    f"Baixa carnê recebível #{receivable_id} - {customer} ({db_row[4]}/{db_row[5]})",
                    paid_at,
                ),
            )
            remaining_customer = self._remaining_carne_for_customer(
                conn,
                customer_id=db_row[2],
                customer_name=db_row[3] or customer,
            )
            receipt_text = gerar_comprovante_pagamento_carne_texto(
                receivable_id=receivable_id,
                sale_id=db_row[1],
                customer_name=db_row[3] or customer,
                installment_no=db_row[4],
                installment_count=db_row[5],
                paid_value=paid_value,
                remaining_installment_value=max(0.0, new_remaining),
                remaining_customer_installments=remaining_customer["installments"],
                remaining_customer_value=remaining_customer["value"],
                paid_at=paid_at,
                paid_by=paid_by,
                columns=COUPON_COLUMNS,
            )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            QMessageBox.critical(self, "Baixa de carnê", str(exc))
            return
        finally:
            conn.close()
        self._print_carne_payment_receipt(receipt_text)
        self.refresh_delinquency()
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("receivables_changed", {"id": receivable_id, "paid": paid_value})
            self.bus.emit("sale_finalized", {"source": "carne_payment"})

    @staticmethod
    def _percent(value: float) -> str:
        return f"{float(value or 0.0):,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")

    @staticmethod
    def _set_card_value(card: QFrame, value: str):
        label = card.findChild(QLabel, "CardValue")
        if label:
            label.setText(value)

    @staticmethod
    def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
        try:
            return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
        except sqlite3.Error:
            return set()

    def _profit_data_for_month(self, start: datetime, end: datetime) -> dict:
        conn = sqlite3.connect(self._db_path)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
            if not {"sales", "sale_items", "products"}.issubset(tables):
                return {"revenue": 0.0, "cost": 0.0, "profit": 0.0, "margin": 0.0, "sales_count": 0, "products": []}

            sales_cols = self._table_columns(conn, "sales")
            item_cols = self._table_columns(conn, "sale_items")
            product_cols = self._table_columns(conn, "products")
            created_expr = "s.created_at" if "created_at" in sales_cols else "NULL"
            timestamp_expr = "s.timestamp" if "timestamp" in sales_cols else "NULL"
            unit_expr = "si.unit_price" if "unit_price" in item_cols else "0"
            price_expr = "p.price" if "price" in product_cols else "0"
            cost_expr = "p.cost_price" if "cost_price" in product_cols else "0"
            sku_expr = "p.sku" if "sku" in product_cols else "''"
            stock_expr = "p.stock_qty" if "stock_qty" in product_cols else "0"

            rows = conn.execute(
                f"""
                SELECT s.id,
                       {created_expr} AS created_at,
                       {timestamp_expr} AS sale_timestamp,
                       si.product_id,
                       COALESCE(p.name, 'Produto removido') AS product_name,
                       COALESCE({sku_expr}, '') AS sku,
                       COALESCE(si.qty, 0) AS qty,
                       COALESCE({unit_expr}, 0) AS unit_price,
                       COALESCE({price_expr}, 0) AS current_price,
                       COALESCE({cost_expr}, 0) AS cost_price,
                       COALESCE({stock_expr}, 0) AS stock_qty
                  FROM sale_items si
                  JOIN sales s ON s.id = si.sale_id
                  LEFT JOIN products p ON p.id = si.product_id
                 ORDER BY s.id ASC, si.id ASC
                """
            ).fetchall()
        finally:
            conn.close()

        products: dict[int | str, dict] = {}
        sale_ids: set[int] = set()
        total_revenue = 0.0
        total_cost = 0.0

        for row in rows:
            sale_id = int(row[0])
            sold_at = self._parse_datetime(row[1]) or self._parse_datetime(row[2])
            if not sold_at or sold_at < start or sold_at >= end:
                continue

            product_id = row[3]
            key = int(product_id) if product_id is not None else f"sem-produto-{row[4]}"
            name = str(row[4] or "Produto removido")
            sku = str(row[5] or "")
            qty = self._safe_float(row[6])
            unit_price = self._safe_float(row[7])
            current_price = self._safe_float(row[8])
            cost_price = self._safe_float(row[9])
            stock_qty = self._safe_float(row[10])
            sale_price = unit_price if unit_price > 0 else current_price
            revenue = qty * sale_price
            cost = qty * cost_price

            total_revenue += revenue
            total_cost += cost
            sale_ids.add(sale_id)

            item = products.setdefault(
                key,
                {
                    "name": name,
                    "sku": sku,
                    "qty": 0.0,
                    "revenue": 0.0,
                    "cost": 0.0,
                    "profit": 0.0,
                    "stock_qty": stock_qty,
                },
            )
            item["qty"] += qty
            item["revenue"] += revenue
            item["cost"] += cost
            item["profit"] += revenue - cost
            item["stock_qty"] = stock_qty

        product_rows = sorted(
            products.values(),
            key=lambda item: (-float(item["qty"]), -float(item["profit"]), str(item["name"]).lower()),
        )
        profit = total_revenue - total_cost
        margin = (profit / total_revenue * 100.0) if total_revenue > 0 else 0.0
        return {
            "revenue": total_revenue,
            "cost": total_cost,
            "profit": profit,
            "margin": margin,
            "sales_count": len(sale_ids),
            "products": product_rows,
        }

    def refresh_profit(self):
        if not hasattr(self, "cmb_profit_month") or self.cmb_profit_month.count() == 0:
            return
        selected = self.cmb_profit_month.currentData()
        if not selected:
            return
        year, month = selected
        start, end = self._month_bounds(int(year), int(month))
        data = self._profit_data_for_month(start, end)

        self._set_card_value(self.card_profit_revenue, _money(data["revenue"]))
        self._set_card_value(self.card_profit_cost, _money(data["cost"]))
        self._set_card_value(self.card_profit_gross, _money(data["profit"]))
        self._set_card_value(self.card_profit_margin, self._percent(data["margin"]))
        self._set_card_value(self.card_profit_sales, str(data["sales_count"]))

        if self.cmb_profit_month.currentIndex() == 0:
            self._set_card_value(self.card_closed_month_profit, _money(data["profit"]))

        self.table_month_top_sellers.setRowCount(0)
        for item in data["products"]:
            r = self.table_month_top_sellers.rowCount()
            self.table_month_top_sellers.insertRow(r)
            revenue = float(item["revenue"] or 0.0)
            profit = float(item["profit"] or 0.0)
            margin = (profit / revenue * 100.0) if revenue > 0 else 0.0
            values = [
                str(item["name"] or "-"),
                str(item["sku"] or "-"),
                f"{float(item['qty']):,.0f}".replace(",", "."),
                _money(revenue),
                _money(item["cost"]),
                _money(profit),
                self._percent(margin),
                f"{float(item['stock_qty']):,.0f}".replace(",", "."),
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col in (2, 7):
                    cell.setTextAlignment(Qt.AlignCenter)
                if col in (3, 4, 5, 6):
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_month_top_sellers.setItem(r, col, cell)

    def open_entry_page(self):
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("open_inventory_page")

    def refresh_all(self):
        try:
            self.btn_refresh.setEnabled(False)
            self.refresh_stock()
            self.refresh_profit()
            self.refresh_rotation()
            self.refresh_delinquency()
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
