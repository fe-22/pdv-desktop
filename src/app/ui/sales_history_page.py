from __future__ import annotations
import sqlite3
import json
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, 
    QTableWidgetItem, QMessageBox, QAbstractItemView, QHeaderView, QLabel, QFrame, QDialog,
    QDialogButtonBox, QDoubleSpinBox
)
from PySide6.QtCore import Qt, QSettings
from PySide6.QtGui import QTextDocument
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter, QPrinterInfo
import httpx
from app.clients.api_client import ApiClient
from app.core.auth import current_session
from app.core.config import settings
from app.utils.audit_logger import AuditLogger
from app.utils.commission_engine import CommissionEngine
from app.ui.sale_exchange_dialog import SaleExchangeDialog


LOCAL_TIMEZONE = ZoneInfo("America/Sao_Paulo")


class CommissionSettingsDialog(QDialog):
    def __init__(self, parent, sellers: list[str], rates: dict[str, float]):
        super().__init__(parent)
        self.setWindowTitle("Configurar comissão por vendedor")
        self.resize(520, 360)
        self.setStyleSheet("""
            QDialog { background-color: #ffffff; color: #111827; }
            QLabel { color: #111827; }
            QTableWidget {
                background-color: #ffffff;
                color: #111827;
                gridline-color: #e5e7eb;
                border: 1px solid #d1d5db;
            }
            QHeaderView::section {
                background-color: #f3f4f6;
                color: #111827;
                font-weight: 700;
                padding: 6px;
            }
            QDoubleSpinBox {
                background-color: #ffffff;
                color: #111827;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 4px;
            }
            QPushButton {
                color: #111827;
                background-color: #f3f4f6;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 8px 12px;
                font-weight: 700;
            }
        """)

        layout = QVBoxLayout(self)
        info = QLabel("Informe o percentual de comissão de cada vendedor. Use 0% para sem comissão.")
        layout.addWidget(info)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Vendedor", "Comissão (%)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        layout.addWidget(self.table)

        for seller in sellers:
            row = self.table.rowCount()
            self.table.insertRow(row)
            seller_item = QTableWidgetItem(seller)
            seller_item.setFlags(seller_item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, 0, seller_item)

            spin = QDoubleSpinBox()
            spin.setRange(0.0, 100.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.25)
            spin.setSuffix(" %")
            spin.setValue(float(rates.get(seller, 0.0) or 0.0))
            self.table.setCellWidget(row, 1, spin)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            spin = self.table.cellWidget(row, 1)
            if item is None or spin is None:
                continue
            out[item.text()] = float(spin.value())
        return out


class SalesHistoryPage(QWidget):
    COMMISSION_RATES_KEY = "sales_history/commission_rates_by_seller"
    PAYMENT_METHOD_LABELS = {
        "cash": "Dinheiro",
        "pix": "Pix",
        "card": "Cartão",
        "carne": "Carnê",
        "credit": "Vale Crédito",
        "gift_card": "Vale Presente",
    }

    def __init__(self, api_base_url: str, bus=None, go_home_callback=None):
        super().__init__()
        self.setObjectName("SalesHistoryPage")
        self.client = ApiClient(api_base_url)
        self._db_path = settings.db_file_path
        self.bus = bus
        self.go_home_callback = go_home_callback
        self.settings = QSettings("Fthec_Sistemas", "FTHECERPEnterprise")
        self.sales: list[dict] = []
        self.setStyleSheet("""
            QWidget#SalesHistoryPage { background-color: #f8fafc; }
            QWidget { color: #111827; }
            QLabel { color: #111827; }
            QTableWidget {
                background-color: #ffffff;
                color: #111827;
                gridline-color: #e5e7eb;
                border: 1px solid #d1d5db;
                border-radius: 8px;
                alternate-background-color: #f9fafb;
            }
            QTableWidget::item { color: #111827; padding: 6px; }
            QTableWidget::item:selected { background: #e5e7eb; color: #111827; }
            QHeaderView::section {
                background-color: #f3f4f6;
                color: #111827;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid #d1d5db;
            }
            QPushButton {
                color: #111827;
                background-color: #f3f4f6;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 8px 12px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #e5e7eb; }
            QPushButton:disabled { color: #6b7280; background-color: #e5e7eb; }
        """)

        if self.bus:
            # Inscreve para atualizar quando houver mudanças no sistema
            self.bus.subscribe("stock_changed", self.load_sales)
            self.bus.subscribe("sale_finalized", self.load_sales)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(20, 20, 20, 20)
        self.main_layout.setSpacing(15)

        # 1. CABEÇALHO E PERFORMANCE
        header_lay = QVBoxLayout()
        title_row = QHBoxLayout()
        header_title = QLabel("🛡️ Histórico de Vendas e Auditoria de Performance")
        header_title.setStyleSheet("font-size: 20px; font-weight: bold; color: #94a3b8;")
        title_row.addWidget(header_title)
        title_row.addStretch(1)

        self.btn_home = QPushButton("🏠 Voltar para Home")
        self.btn_home.setFixedHeight(38)
        self.btn_home.setStyleSheet(
            "background-color: #ffffff; color: #111827; font-weight: bold; "
            "padding: 8px 14px; border: 1px solid #cbd5e1; border-radius: 8px;"
        )
        if self.go_home_callback:
            self.btn_home.clicked.connect(self.go_home_callback)
        else:
            self.btn_home.setEnabled(False)
        title_row.addWidget(self.btn_home)
        header_lay.addLayout(title_row)

        # Painel de Cards de Performance (Visão Gerencial)
        self.perf_layout = QHBoxLayout()
        self.card_top_vendedor = self.create_mini_card("🥇 TOP VENDEDOR", "---", "#f1c40f")
        self.card_ticket_medio = self.create_mini_card("📊 TICKET MÉDIO", "R$ 0,00", "#94a3b8")
        self.card_total_comissao = self.create_mini_card("💰 COMISSÕES TOTAIS", "R$ 0,00", "#27ae60")
        
        self.perf_layout.addWidget(self.card_top_vendedor)
        self.perf_layout.addWidget(self.card_ticket_medio)
        
        self.perf_layout.addWidget(self.card_total_comissao)
            
        header_lay.addLayout(self.perf_layout)
        self.main_layout.addLayout(header_lay)

        # 2. TABELA DE VENDAS (Expandida para Auditoria)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["ID Venda", "Data/Hora", "Vendedor", "Produtos vendidos", "Total (R$)", "Comissão"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self.load_selected_sale_items)
        self.table.setColumnHidden(5, True)
        self.main_layout.addWidget(self.table)

        self.items_table = QTableWidget(0, 6)
        self.items_table.setHorizontalHeaderLabels(["Item", "Produto", "Qtd", "Grade", "Unitário", "Subtotal"])
        self.items_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.items_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.items_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.items_table.setAlternatingRowColors(True)
        items_label = QLabel("Itens da venda selecionada")
        items_label.setStyleSheet("font-weight: bold; color: #94a3b8;")
        self.main_layout.addWidget(items_label)
        self.main_layout.addWidget(self.items_table)

        # 3. BARRA DE AÇÕES INFERIOR
        actions = QHBoxLayout()
        
        self.btn_cancel = QPushButton("🗑️ Cancelar Venda Selecionada")
        self.btn_cancel.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold; padding: 10px; border-radius: 5px;")
        self.btn_cancel.clicked.connect(self.cancel_sale)
        
        # Vendedores não podem cancelar vendas sozinhos
        if not current_session.has_permission("gerente"):
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setToolTip("Apenas gerentes podem cancelar vendas efetuadas.")

        self.btn_refresh = QPushButton("🔄 Atualizar Lista (F5)")
        self.btn_refresh.setFixedWidth(180)
        self.btn_refresh.setFixedHeight(40)
        self.btn_refresh.clicked.connect(self.load_sales)
        self.btn_exchange = QPushButton("🔁 Trocar item vendido")
        self.btn_exchange.setFixedHeight(40)
        self.btn_exchange.clicked.connect(self.exchange_selected_item)
        self.btn_commissions = QPushButton("⚙️ Configurar comissões")
        self.btn_commissions.setFixedHeight(40)
        self.btn_commissions.clicked.connect(self.configure_commissions)
        self.btn_print_day = QPushButton("🖨️ Dia")
        self.btn_print_day.setFixedHeight(40)
        self.btn_print_day.clicked.connect(lambda: self.print_sales_report("day"))
        self.btn_print_week = QPushButton("🖨️ Semana")
        self.btn_print_week.setFixedHeight(40)
        self.btn_print_week.clicked.connect(lambda: self.print_sales_report("week"))
        self.btn_print_month = QPushButton("🖨️ Mês")
        self.btn_print_month.setFixedHeight(40)
        self.btn_print_month.clicked.connect(lambda: self.print_sales_report("month"))
        self.btn_carne = QPushButton("👥 Compras no carnê")
        self.btn_carne.setFixedHeight(40)
        self.btn_carne.clicked.connect(self.show_carne_purchases)
        
        actions.addWidget(self.btn_cancel)
        actions.addWidget(self.btn_exchange)
        actions.addWidget(self.btn_commissions)
        actions.addWidget(self.btn_print_day)
        actions.addWidget(self.btn_print_week)
        actions.addWidget(self.btn_print_month)
        actions.addWidget(self.btn_carne)
        actions.addStretch(1)
        actions.addWidget(self.btn_refresh)
        self.main_layout.addLayout(actions)

        self._sync_permission_visibility()
        self.load_sales()

    def _ensure_exchange_records_table(self):
        conn = sqlite3.connect(self._db_path)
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

    def _record_exchange_operation(self, data: dict, old_item: dict | None, new_product: dict | None):
        self._ensure_exchange_records_table()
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
                datetime.now().isoformat(),
            ),
        )
        conn.commit()
        conn.close()

    def _ensure_financial_receivables_table(self):
        conn = sqlite3.connect(self._db_path)
        try:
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
                CREATE UNIQUE INDEX IF NOT EXISTS idx_financial_receivables_sale_installment
                ON financial_receivables (sale_id, installment_no)
                WHERE sale_id IS NOT NULL
                """
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _safe_float(value, default: float = 0.0) -> float:
        try:
            return float(value if value is not None else default)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _money(value) -> str:
        amount = SalesHistoryPage._safe_float(value)
        return f"R$ {amount:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")

    @classmethod
    def _payment_label(cls, payment_method: str | None) -> str:
        code = (payment_method or "cash").strip().lower()
        return cls.PAYMENT_METHOD_LABELS.get(code, payment_method or "Dinheiro")

    @staticmethod
    def _normalize_parsed_datetime(parsed: datetime, assume_utc_naive: bool = False) -> datetime:
        if parsed.tzinfo is not None:
            return parsed.astimezone(LOCAL_TIMEZONE).replace(tzinfo=None)
        if assume_utc_naive:
            return parsed.replace(tzinfo=timezone.utc).astimezone(LOCAL_TIMEZONE).replace(tzinfo=None)
        return parsed.replace(tzinfo=None)

    @staticmethod
    def _parse_sale_datetime(raw, *, assume_utc_naive: bool = False) -> datetime | None:
        if isinstance(raw, datetime):
            return SalesHistoryPage._normalize_parsed_datetime(raw, assume_utc_naive)
        if isinstance(raw, date):
            return datetime.combine(raw, time.min)

        text = str(raw or "").strip()
        if not text:
            return None

        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return SalesHistoryPage._normalize_parsed_datetime(parsed, assume_utc_naive)
        except ValueError:
            pass

        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(text[:19], fmt)
                return SalesHistoryPage._normalize_parsed_datetime(parsed, assume_utc_naive)
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_date(raw) -> date | None:
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        text = str(raw or "").strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        parsed = SalesHistoryPage._parse_sale_datetime(text)
        return parsed.date() if parsed else None

    @classmethod
    def _format_datetime_br(cls, raw, *, assume_utc_naive: bool = False) -> str:
        parsed = cls._parse_sale_datetime(raw, assume_utc_naive=assume_utc_naive)
        if parsed:
            return parsed.strftime("%d/%m/%Y %H:%M")
        return str(raw or "-")[:19]

    @classmethod
    def _format_date_br(cls, raw) -> str:
        parsed = cls._parse_date(raw)
        if parsed:
            return parsed.strftime("%d/%m/%Y")
        return str(raw or "-")[:10]

    def _period_range(self, period: str) -> tuple[datetime, datetime, str, str]:
        today = date.today()
        if period == "day":
            start_date = today
            end_date = today + timedelta(days=1)
            title = f"Vendas do dia {today.strftime('%d/%m/%Y')}"
            slug = today.strftime("dia_%Y%m%d")
        elif period == "week":
            start_date = today - timedelta(days=today.weekday())
            end_date = start_date + timedelta(days=7)
            title = (
                "Vendas da semana "
                f"{start_date.strftime('%d/%m/%Y')} a {(end_date - timedelta(days=1)).strftime('%d/%m/%Y')}"
            )
            slug = f"semana_{start_date.strftime('%Y%m%d')}"
        else:
            start_date = today.replace(day=1)
            if today.month == 12:
                end_date = date(today.year + 1, 1, 1)
            else:
                end_date = date(today.year, today.month + 1, 1)
            title = f"Vendas do mês {today.strftime('%m/%Y')}"
            slug = today.strftime("mes_%Y%m")

        return datetime.combine(start_date, time.min), datetime.combine(end_date, time.min), title, slug

    def _sales_in_period(self, start_at: datetime, end_at: datetime) -> list[dict]:
        rows: list[dict] = []
        for sale in self.sales:
            created_at = self._parse_sale_datetime(sale.get("created_at"), assume_utc_naive=True)
            if created_at and start_at <= created_at < end_at:
                rows.append(sale)
        return rows

    def _sale_customer_lookup(self) -> dict[int, str]:
        lookup: dict[int, str] = {}
        try:
            self._ensure_financial_receivables_table()
            conn = sqlite3.connect(self._db_path)
            try:
                rows = conn.execute(
                    """
                    SELECT sale_id, MIN(customer_name)
                      FROM financial_receivables
                     WHERE sale_id IS NOT NULL
                       AND TRIM(COALESCE(customer_name, '')) <> ''
                     GROUP BY sale_id
                    """
                ).fetchall()
                for sale_id, customer_name in rows:
                    if sale_id is not None and customer_name:
                        lookup[int(sale_id)] = str(customer_name)

                rows = conn.execute(
                    """
                    SELECT sale_id, MIN(customer_name)
                      FROM customer_purchases
                     WHERE sale_id IS NOT NULL
                       AND TRIM(COALESCE(customer_name, '')) <> ''
                       AND customer_name <> 'Consumidor Final'
                     GROUP BY sale_id
                    """
                ).fetchall()
                for sale_id, customer_name in rows:
                    if sale_id is not None and customer_name and int(sale_id) not in lookup:
                        lookup[int(sale_id)] = str(customer_name)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            print(f"Erro ao consultar clientes das vendas: {exc}")
        return lookup

    def _items_report_summary(self, sale: dict) -> str:
        items = sale.get("items") or []
        labels = []
        for item in items:
            qty = int(item.get("qty", 0) or 0)
            product = item.get("product_name") or f"Produto #{item.get('product_id')}"
            labels.append(f"{qty}x {product}")
        return "; ".join(labels) if labels else "-"

    def _print_document(self, document: QTextDocument, printer: QPrinter):
        print_method = getattr(document, "print_", None) or getattr(document, "print")
        print_method(printer)

    def _save_report_html(self, html: str, doc_name: str) -> Path | None:
        try:
            out_dir = Path(settings.backup_dir) / "relatorios"
            out_dir.mkdir(parents=True, exist_ok=True)
            file_path = out_dir / f"{doc_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            file_path.write_text(html, encoding="utf-8")
            return file_path
        except Exception as exc:
            print(f"Erro ao salvar relatório HTML: {exc}")
            return None

    def _print_html_report(self, html: str, doc_name: str, window_title: str):
        file_path = self._save_report_html(html, doc_name)
        if not QPrinterInfo.availablePrinters():
            suffix = f"\nArquivo salvo: {file_path}" if file_path else ""
            QMessageBox.warning(
                self,
                window_title,
                f"Nenhuma impressora instalada foi encontrada.{suffix}",
            )
            return

        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(doc_name)
        document = QTextDocument()
        document.setHtml(html)

        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle(window_title)
        preview.resize(1000, 760)
        preview.paintRequested.connect(lambda target_printer: self._print_document(document, target_printer))
        preview.exec()

    def _build_sales_report_html(self, title: str, start_at: datetime, end_at: datetime, sales: list[dict]) -> str:
        customer_by_sale = self._sale_customer_lookup()
        total_sales = 0.0
        totals_by_payment: dict[str, float] = {}
        totals_by_seller: dict[str, float] = {}
        row_html: list[str] = []

        for sale in sales:
            sale_total = self._safe_float(sale.get("total"))
            total_sales += sale_total
            payment = self._payment_label(sale.get("payment_method"))
            totals_by_payment[payment] = totals_by_payment.get(payment, 0.0) + sale_total
            seller = self._seller_name(sale)
            totals_by_seller[seller] = totals_by_seller.get(seller, 0.0) + sale_total

            sale_id = sale.get("id")
            try:
                customer = customer_by_sale.get(int(sale_id), "-")
            except (TypeError, ValueError):
                customer = "-"

            row_html.append(
                "<tr>"
                f"<td>#{escape(str(sale_id or '-'))}</td>"
                f"<td>{escape(self._format_datetime_br(sale.get('created_at'), assume_utc_naive=True))}</td>"
                f"<td>{escape(payment)}</td>"
                f"<td>{escape(str(customer or '-'))}</td>"
                f"<td>{escape(seller)}</td>"
                f"<td class='right'>{escape(self._money(sale_total))}</td>"
                f"<td>{escape(self._items_report_summary(sale))}</td>"
                "</tr>"
            )

        if not row_html:
            row_html.append("<tr><td colspan='7' class='empty'>Nenhuma venda encontrada no período.</td></tr>")

        payment_rows = "".join(
            f"<tr><td>{escape(method)}</td><td class='right'>{escape(self._money(total))}</td></tr>"
            for method, total in sorted(totals_by_payment.items(), key=lambda item: item[0].lower())
        ) or "<tr><td colspan='2' class='empty'>Sem vendas</td></tr>"

        seller_rows = "".join(
            f"<tr><td>{escape(seller)}</td><td class='right'>{escape(self._money(total))}</td></tr>"
            for seller, total in sorted(totals_by_seller.items(), key=lambda item: item[1], reverse=True)
        ) or "<tr><td colspan='2' class='empty'>Sem vendas</td></tr>"

        ticket = total_sales / len(sales) if sales else 0.0
        period_label = f"{start_at.strftime('%d/%m/%Y')} a {(end_at - timedelta(days=1)).strftime('%d/%m/%Y')}"
        generated_at = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        return f"""
        <!doctype html>
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{ font-family: Arial, sans-serif; color: #111827; font-size: 10pt; }}
                h1 {{ font-size: 20pt; margin: 0 0 4px; }}
                h2 {{ font-size: 13pt; margin: 18px 0 8px; }}
                .muted {{ color: #4b5563; margin-bottom: 14px; }}
                .cards {{ display: table; width: 100%; margin: 12px 0 18px; border-spacing: 8px; }}
                .card {{ display: table-cell; border: 1px solid #d1d5db; border-radius: 8px; padding: 10px; }}
                .label {{ color: #6b7280; font-size: 8pt; text-transform: uppercase; }}
                .value {{ font-size: 16pt; font-weight: bold; margin-top: 4px; }}
                table {{ border-collapse: collapse; width: 100%; margin-top: 6px; }}
                th {{ background: #f3f4f6; text-align: left; font-weight: bold; }}
                th, td {{ border: 1px solid #d1d5db; padding: 6px; vertical-align: top; }}
                .right {{ text-align: right; white-space: nowrap; }}
                .empty {{ text-align: center; color: #6b7280; padding: 18px; }}
            </style>
        </head>
        <body>
            <h1>{escape(title)}</h1>
            <div class="muted">Período: {escape(period_label)} | Gerado em: {escape(generated_at)}</div>
            <div class="cards">
                <div class="card"><div class="label">Vendas</div><div class="value">{len(sales)}</div></div>
                <div class="card"><div class="label">Total vendido</div><div class="value">{escape(self._money(total_sales))}</div></div>
                <div class="card"><div class="label">Ticket médio</div><div class="value">{escape(self._money(ticket))}</div></div>
            </div>
            <h2>Resumo por forma de pagamento</h2>
            <table>
                <thead><tr><th>Forma de pagamento</th><th class="right">Total</th></tr></thead>
                <tbody>{payment_rows}</tbody>
            </table>
            <h2>Resumo por vendedor</h2>
            <table>
                <thead><tr><th>Vendedor</th><th class="right">Total</th></tr></thead>
                <tbody>{seller_rows}</tbody>
            </table>
            <h2>Vendas detalhadas</h2>
            <table>
                <thead>
                    <tr>
                        <th>Venda</th>
                        <th>Data/Hora</th>
                        <th>Pagamento</th>
                        <th>Cliente</th>
                        <th>Vendedor</th>
                        <th class="right">Total</th>
                        <th>Itens</th>
                    </tr>
                </thead>
                <tbody>{''.join(row_html)}</tbody>
            </table>
        </body>
        </html>
        """

    def print_sales_report(self, period: str):
        if not self.sales:
            self.load_sales()

        start_at, end_at, title, slug = self._period_range(period)
        sales = self._sales_in_period(start_at, end_at)
        html = self._build_sales_report_html(title, start_at, end_at, sales)
        self._print_html_report(html, f"relatorio_vendas_{slug}", title)

    def _carne_receivables(self) -> list[dict]:
        self._ensure_financial_receivables_table()
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT sale_id, customer_id, customer_name, installment_no, installment_count,
                       due_date, amount, status, payment_method, notes, created_at, paid_at,
                       COALESCE(remaining_amount, amount) AS remaining_amount,
                       COALESCE(paid_amount, 0) AS paid_amount
                  FROM financial_receivables
                 WHERE LOWER(COALESCE(payment_method, 'carne')) = 'carne'
                 ORDER BY customer_name COLLATE NOCASE ASC,
                          sale_id DESC,
                          installment_no ASC
                """
            ).fetchall()
            out = []
            for row in rows:
                item = dict(row)
                item["original_amount"] = float(item.get("amount") or 0.0)
                item["amount"] = float(item.get("remaining_amount") if item.get("remaining_amount") is not None else item["original_amount"])
                item["paid_amount"] = float(item.get("paid_amount") or 0.0)
                out.append(item)
            return out
        finally:
            conn.close()

    def _receivable_status_label(self, row: dict) -> str:
        status = str(row.get("status") or "open").strip().lower()
        if status == "paid":
            return "Pago"
        if status in {"partial", "paga parcialmente", "pago parcialmente"}:
            return "Pago parcialmente"
        due_date = self._parse_date(row.get("due_date"))
        if due_date and due_date < date.today():
            return "Vencido"
        return "Aberto"

    def _carne_summary(self, rows: list[dict]) -> dict[str, float | int]:
        buyers = set()
        total = open_total = paid_total = overdue_total = 0.0
        for row in rows:
            customer = str(row.get("customer_name") or "").strip()
            if customer:
                buyers.add(customer.casefold())
            amount = self._safe_float(row.get("amount"))
            original_amount = self._safe_float(row.get("original_amount"), amount)
            paid_amount = self._safe_float(row.get("paid_amount"))
            total += original_amount
            status = self._receivable_status_label(row)
            if status == "Pago":
                paid_total += paid_amount if paid_amount > 0 else original_amount
            elif status == "Vencido":
                open_total += amount
                overdue_total += amount
            else:
                open_total += amount
                if paid_amount > 0:
                    paid_total += paid_amount
        return {
            "buyers": len(buyers),
            "installments": len(rows),
            "total": total,
            "open": open_total,
            "paid": paid_total,
            "overdue": overdue_total,
        }

    def show_carne_purchases(self):
        rows = self._carne_receivables()
        if not rows:
            QMessageBox.information(self, "Compras no carnê", "Nenhuma compra no carnê foi encontrada.")
            return

        summary = self._carne_summary(rows)
        dlg = QDialog(self)
        dlg.setWindowTitle("Compras no carnê")
        dlg.resize(1100, 620)
        dlg.setStyleSheet("""
            QDialog { background-color: #ffffff; color: #111827; }
            QLabel { color: #111827; }
            QTableWidget {
                background-color: #ffffff;
                color: #111827;
                gridline-color: #e5e7eb;
                border: 1px solid #d1d5db;
            }
            QHeaderView::section {
                background-color: #f3f4f6;
                color: #111827;
                font-weight: 700;
                padding: 6px;
            }
            QPushButton {
                color: #111827;
                background-color: #f3f4f6;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 8px 12px;
                font-weight: 700;
            }
        """)

        layout = QVBoxLayout(dlg)
        title = QLabel("Clientes que compraram no carnê")
        title.setStyleSheet("font-size: 18px; font-weight: 800;")
        layout.addWidget(title)

        info = QLabel(
            f"Clientes: {summary['buyers']} | Parcelas: {summary['installments']} | "
            f"Total: {self._money(summary['total'])} | Aberto: {self._money(summary['open'])} | "
            f"Vencido: {self._money(summary['overdue'])} | Pago: {self._money(summary['paid'])}"
        )
        info.setStyleSheet("font-weight: 700; color: #374151;")
        layout.addWidget(info)

        table = QTableWidget(0, 8)
        table.setHorizontalHeaderLabels(["Cliente", "Venda", "Parcela", "Vencimento", "Valor", "Status", "Criado em", "Observação"])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setAlternatingRowColors(True)
        layout.addWidget(table)

        for row_data in rows:
            row = table.rowCount()
            table.insertRow(row)
            sale_id = row_data.get("sale_id")
            sale_label = f"#{sale_id}" if sale_id is not None else "-"
            parcel_label = f"{int(row_data.get('installment_no') or 1)}/{int(row_data.get('installment_count') or 1)}"
            values = [
                row_data.get("customer_name") or "-",
                sale_label,
                parcel_label,
                self._format_date_br(row_data.get("due_date")),
                self._money(row_data.get("amount")),
                self._receivable_status_label(row_data),
                self._format_datetime_br(row_data.get("created_at")),
                row_data.get("notes") or "",
            ]
            for col, value in enumerate(values):
                table.setItem(row, col, QTableWidgetItem(str(value)))

        buttons = QHBoxLayout()
        btn_print = QPushButton("🖨️ Imprimir visão")
        btn_print.clicked.connect(lambda: self.print_carne_report(rows))
        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(dlg.accept)
        buttons.addStretch(1)
        buttons.addWidget(btn_print)
        buttons.addWidget(btn_close)
        layout.addLayout(buttons)

        dlg.exec()

    def _build_carne_report_html(self, rows: list[dict]) -> str:
        summary = self._carne_summary(rows)
        generated_at = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        by_customer: dict[str, dict[str, float | int | set]] = {}
        parcel_rows: list[str] = []

        for row in rows:
            customer = str(row.get("customer_name") or "-").strip() or "-"
            amount = self._safe_float(row.get("amount"))
            original_amount = self._safe_float(row.get("original_amount"), amount)
            paid_amount = self._safe_float(row.get("paid_amount"))
            status = self._receivable_status_label(row)
            customer_data = by_customer.setdefault(
                customer,
                {"sales": set(), "installments": 0, "total": 0.0, "open": 0.0, "paid": 0.0, "overdue": 0.0},
            )
            if row.get("sale_id") is not None:
                customer_data["sales"].add(row.get("sale_id"))
            customer_data["installments"] = int(customer_data["installments"]) + 1
            customer_data["total"] = float(customer_data["total"]) + original_amount
            if status == "Pago":
                customer_data["paid"] = float(customer_data["paid"]) + (paid_amount if paid_amount > 0 else original_amount)
            elif status == "Vencido":
                customer_data["open"] = float(customer_data["open"]) + amount
                customer_data["overdue"] = float(customer_data["overdue"]) + amount
                if paid_amount > 0:
                    customer_data["paid"] = float(customer_data["paid"]) + paid_amount
            else:
                customer_data["open"] = float(customer_data["open"]) + amount
                if paid_amount > 0:
                    customer_data["paid"] = float(customer_data["paid"]) + paid_amount

            sale_id = row.get("sale_id")
            sale_label = f"#{sale_id}" if sale_id is not None else "-"
            parcel_rows.append(
                "<tr>"
                f"<td>{escape(customer)}</td>"
                f"<td>{escape(sale_label)}</td>"
                f"<td>{int(row.get('installment_no') or 1)}/{int(row.get('installment_count') or 1)}</td>"
                f"<td>{escape(self._format_date_br(row.get('due_date')))}</td>"
                f"<td class='right'>{escape(self._money(amount))}</td>"
                f"<td>{escape(status)}</td>"
                f"<td>{escape(self._format_datetime_br(row.get('created_at')))}</td>"
                f"<td>{escape(str(row.get('notes') or ''))}</td>"
                "</tr>"
            )

        customer_rows = []
        for customer, data in sorted(by_customer.items(), key=lambda item: item[0].lower()):
            sales_count = len(data["sales"])
            customer_rows.append(
                "<tr>"
                f"<td>{escape(customer)}</td>"
                f"<td class='right'>{sales_count}</td>"
                f"<td class='right'>{int(data['installments'])}</td>"
                f"<td class='right'>{escape(self._money(data['total']))}</td>"
                f"<td class='right'>{escape(self._money(data['open']))}</td>"
                f"<td class='right'>{escape(self._money(data['overdue']))}</td>"
                f"<td class='right'>{escape(self._money(data['paid']))}</td>"
                "</tr>"
            )

        return f"""
        <!doctype html>
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{ font-family: Arial, sans-serif; color: #111827; font-size: 10pt; }}
                h1 {{ font-size: 20pt; margin: 0 0 4px; }}
                h2 {{ font-size: 13pt; margin: 18px 0 8px; }}
                .muted {{ color: #4b5563; margin-bottom: 14px; }}
                .cards {{ display: table; width: 100%; margin: 12px 0 18px; border-spacing: 8px; }}
                .card {{ display: table-cell; border: 1px solid #d1d5db; border-radius: 8px; padding: 10px; }}
                .label {{ color: #6b7280; font-size: 8pt; text-transform: uppercase; }}
                .value {{ font-size: 15pt; font-weight: bold; margin-top: 4px; }}
                table {{ border-collapse: collapse; width: 100%; margin-top: 6px; }}
                th {{ background: #f3f4f6; text-align: left; font-weight: bold; }}
                th, td {{ border: 1px solid #d1d5db; padding: 6px; vertical-align: top; }}
                .right {{ text-align: right; white-space: nowrap; }}
            </style>
        </head>
        <body>
            <h1>Compras no carnê</h1>
            <div class="muted">Gerado em: {escape(generated_at)}</div>
            <div class="cards">
                <div class="card"><div class="label">Clientes</div><div class="value">{summary['buyers']}</div></div>
                <div class="card"><div class="label">Parcelas</div><div class="value">{summary['installments']}</div></div>
                <div class="card"><div class="label">Total</div><div class="value">{escape(self._money(summary['total']))}</div></div>
                <div class="card"><div class="label">Aberto</div><div class="value">{escape(self._money(summary['open']))}</div></div>
                <div class="card"><div class="label">Vencido</div><div class="value">{escape(self._money(summary['overdue']))}</div></div>
                <div class="card"><div class="label">Pago</div><div class="value">{escape(self._money(summary['paid']))}</div></div>
            </div>
            <h2>Resumo por cliente</h2>
            <table>
                <thead>
                    <tr>
                        <th>Cliente</th>
                        <th class="right">Vendas</th>
                        <th class="right">Parcelas</th>
                        <th class="right">Total</th>
                        <th class="right">Aberto</th>
                        <th class="right">Vencido</th>
                        <th class="right">Pago</th>
                    </tr>
                </thead>
                <tbody>{''.join(customer_rows)}</tbody>
            </table>
            <h2>Parcelas do carnê</h2>
            <table>
                <thead>
                    <tr>
                        <th>Cliente</th>
                        <th>Venda</th>
                        <th>Parcela</th>
                        <th>Vencimento</th>
                        <th class="right">Valor</th>
                        <th>Status</th>
                        <th>Criado em</th>
                        <th>Observação</th>
                    </tr>
                </thead>
                <tbody>{''.join(parcel_rows)}</tbody>
            </table>
        </body>
        </html>
        """

    def print_carne_report(self, rows: list[dict] | None = None):
        rows = rows if rows is not None else self._carne_receivables()
        if not rows:
            QMessageBox.information(self, "Compras no carnê", "Nenhuma compra no carnê foi encontrada.")
            return
        html = self._build_carne_report_html(rows)
        self._print_html_report(html, "relatorio_compras_carne", "Compras no carnê")

    def create_mini_card(self, title, value, color):
        card = QFrame()
        card.setObjectName("PerfCard")
        card.setStyleSheet(f"background: white; border-left: 6px solid {color}; border-radius: 8px; padding: 12px;")
        lay = QVBoxLayout(card)
        t_lbl = QLabel(title); t_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #7f8c8d;")
        v_lbl = QLabel(value); v_lbl.setStyleSheet(f"font-size: 20px; font-weight: 900; color: {color};")
        lay.addWidget(t_lbl); lay.addWidget(v_lbl)
        return card

    def _can_view_commissions(self) -> bool:
        return current_session.has_permission("gerente")

    def _sync_permission_visibility(self):
        can_manage = self._can_view_commissions()
        self.table.setColumnHidden(5, not can_manage)
        self.card_total_comissao.setVisible(can_manage)
        self.btn_commissions.setVisible(can_manage)
        self.btn_cancel.setEnabled(can_manage)
        self.btn_cancel.setToolTip("" if can_manage else "Apenas gerentes podem cancelar vendas efetuadas.")

    def _load_commission_rates(self) -> dict[str, float]:
        raw = self.settings.value(self.COMMISSION_RATES_KEY, "{}")
        if not isinstance(raw, str):
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        rates: dict[str, float] = {}
        for seller, rate in data.items():
            name = str(seller).strip()
            if not name:
                continue
            try:
                rates[name] = float(rate)
            except (TypeError, ValueError):
                rates[name] = 0.0
        return rates

    def _save_commission_rates(self, rates: dict[str, float]):
        clean = {str(k).strip(): max(0.0, min(float(v), 100.0)) for k, v in rates.items() if str(k).strip()}
        self.settings.setValue(self.COMMISSION_RATES_KEY, json.dumps(clean, ensure_ascii=False))

    def _seller_name(self, sale: dict) -> str:
        return str(sale.get("seller_name") or "Caixa Principal").strip() or "Caixa Principal"

    def _known_sellers(self) -> list[str]:
        sellers = {self._seller_name(sale) for sale in self.sales}
        if not sellers:
            sellers.add(str(getattr(current_session, "user_name", "") or "Caixa Principal"))
        return sorted(sellers, key=str.lower)

    def _commission_rate_for(self, seller: str, rates: dict[str, float]) -> float:
        return float(rates.get(seller, 0.0) or 0.0)

    def configure_commissions(self):
        if not self._can_view_commissions():
            QMessageBox.warning(self, "Comissões", "Apenas gerentes podem configurar comissões.")
            return
        rates = self._load_commission_rates()
        dlg = CommissionSettingsDialog(self, self._known_sellers(), rates)
        if dlg.exec() != QDialog.Accepted:
            return
        rates.update(dlg.values())
        self._save_commission_rates(rates)
        self.load_sales()

    def load_sales(self, *_args, **_kwargs):
        try:
            self._sync_permission_visibility()
            sales = self.client.list_sales()
            self.sales = sales
            self.table.setRowCount(0)
            can_view_commissions = self._can_view_commissions()
            commission_rates = self._load_commission_rates()
            
            total_comissoes_acumuladas = 0.0
            
            for s in sales:
                row = self.table.rowCount()
                self.table.insertRow(row)
                
                vendedor = self._seller_name(s)
                total_venda = s.get('total', 0.0)
                items_summary = self._items_summary(s)
                taxa_comissao = self._commission_rate_for(vendedor, commission_rates)
                comissao = CommissionEngine.calcular_comissao(total_venda, taxa_comissao)
                total_comissoes_acumuladas += comissao

                self.table.setItem(row, 0, QTableWidgetItem(f"#{s['id']}"))
                self.table.setItem(
                    row,
                    1,
                    QTableWidgetItem(self._format_datetime_br(s.get("created_at"), assume_utc_naive=True)),
                )
                self.table.setItem(row, 2, QTableWidgetItem(vendedor))
                self.table.setItem(row, 3, QTableWidgetItem(items_summary))
                self.table.setItem(row, 4, QTableWidgetItem(f"{total_venda:.2f}"))
                
                if can_view_commissions:
                    self.table.setItem(row, 5, QTableWidgetItem(f"{comissao:.2f} ({taxa_comissao:.2f}%)"))
                else:
                    self.table.setItem(row, 5, QTableWidgetItem(""))

            # Atualiza os Cards de Performance
            self.update_performance_cards(sales, total_comissoes_acumuladas)
            if self.table.rowCount() > 0:
                self.table.selectRow(0)
            else:
                self.items_table.setRowCount(0)

        except Exception as e:
            print(f"Erro ao carregar histórico: {e}")

    def _items_summary(self, sale: dict) -> str:
        items = sale.get("items") or []
        if not items:
            return "-"
        labels = []
        for item in items[:4]:
            labels.append(f"{int(item.get('qty', 0) or 0)}x {item.get('product_name') or item.get('product_id')}")
        if len(items) > 4:
            labels.append(f"+{len(items) - 4} item(ns)")
        return "; ".join(labels)

    def _selected_sale(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.sales):
            return None
        return self.sales[row]

    def _selected_item(self) -> dict | None:
        sale = self._selected_sale()
        if not sale:
            return None
        row = self.items_table.currentRow()
        items = sale.get("items") or []
        if row < 0 or row >= len(items):
            return None
        return items[row]

    def load_selected_sale_items(self):
        sale = self._selected_sale()
        self.items_table.setRowCount(0)
        if not sale:
            return
        for item in sale.get("items", []):
            row = self.items_table.rowCount()
            self.items_table.insertRow(row)
            size = item.get("size") or ""
            color = item.get("color") or ""
            grade = size or color or "-"
            unit_price = float(item.get("unit_price", 0.0) or 0.0)
            subtotal = float(item.get("subtotal", 0.0) or 0.0)
            values = [
                f"#{item.get('id')}",
                item.get("product_name") or f"Produto #{item.get('product_id')}",
                str(int(item.get("qty", 0) or 0)),
                grade,
                f"{unit_price:.2f}",
                f"{subtotal:.2f}",
            ]
            for col, value in enumerate(values):
                self.items_table.setItem(row, col, QTableWidgetItem(value))
        if self.items_table.rowCount() > 0:
            self.items_table.selectRow(0)

    def exchange_selected_item(self):
        sale = self._selected_sale()
        if not sale:
            QMessageBox.warning(self, "Troca", "Selecione uma venda.")
            return
        if not sale.get("items"):
            QMessageBox.warning(self, "Troca", "Esta venda não possui itens para troca.")
            return
        item = self._selected_item() or sale.get("items", [None])[0]
        try:
            products = self.client.list_products()
            if not products:
                QMessageBox.warning(self, "Troca", "Não há produtos cadastrados para substituição.")
                return
            dlg = SaleExchangeDialog(
                self,
                sales=self.sales,
                products=products,
                initial_sale_id=int(sale["id"]),
                initial_item_id=int(item["id"]) if item else None,
            )
            if dlg.exec() != QDialog.Accepted:
                return
            data = dlg.values()
            old_item = dlg.current_item()
            new_product = dlg.current_product()
            res = self.client.exchange_sale_item(**data)
            self._record_exchange_operation(data, old_item, new_product)
            self.load_sales()
            if self.bus and hasattr(self.bus, "emit"):
                self.bus.emit("stock_changed")
                self.bus.emit("sale_finalized", res)
            QMessageBox.information(self, "Troca", f"Troca registrada. Novo total: R$ {float(res.get('total', 0.0)):,.2f}")
        except httpx.HTTPStatusError as e:
            detail = str(e)
            try:
                detail = str(e.response.json().get("detail") or detail)
            except Exception:
                pass
            QMessageBox.critical(self, "Troca", detail)
        except Exception as e:
            QMessageBox.critical(self, "Troca", str(e))

    def update_performance_cards(self, sales, total_comissoes):
        if not sales: return
        
        ranking = CommissionEngine.gerar_ranking_vendedores(sales)
        if ranking:
            top_v = max(ranking, key=lambda x: ranking[x]["faturamento"])
            self.card_top_vendedor.findChildren(QLabel)[1].setText(top_v.split(" ")[0])
            
            faturamento_total = sum(s.get('total', 0.0) for s in sales)
            # Ticket Médio: Faturamento / Número de Vendas
            ticket_medio = faturamento_total / len(sales)
            self.card_ticket_medio.findChildren(QLabel)[1].setText(f"R$ {ticket_medio:.2f}")
            
            if current_session.has_permission("gerente"):
                self.card_total_comissao.findChildren(QLabel)[1].setText(f"R$ {total_comissoes:.2f}")

    def cancel_sale(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Atenção", "Selecione uma venda para cancelar.")
            return
        
        sale_id_str = self.table.item(row, 0).text().replace("#", "")
        sale_id = int(sale_id_str)
        
        confirm = QMessageBox.question(
            self, "Confirmar Cancelamento",
            f"Deseja realmente CANCELAR a venda #{sale_id}?\n\nOs produtos voltarão ao estoque e a comissão será estornada.",
            QMessageBox.Yes | QMessageBox.No
        )

        if confirm == QMessageBox.Yes:
            try:
                self.client.delete_sale(sale_id)
                
                # REGISTRO NA CAIXA-PRETA (Auditoria)
                AuditLogger.log("CANCELAMENTO", f"Venda #{sale_id} cancelada por {current_session.user_name}", level="CRITICAL")
                
                self.load_sales()
                
                if self.bus:
                    self.bus.publish("stock_changed")
                    self.bus.publish("products_changed")
                    self.bus.publish("sale_finalized", {"action": "canceled", "id": sale_id})
                
                QMessageBox.information(self, "Sucesso", f"Venda #{sale_id} cancelada com sucesso!")
            except Exception as e:
                QMessageBox.critical(self, "Erro", f"Falha ao cancelar: {e}")
