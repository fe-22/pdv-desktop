from __future__ import annotations
import sqlite3
import json
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget, 
    QTableWidgetItem, QMessageBox, QAbstractItemView, QHeaderView, QLabel, QFrame, QDialog,
    QDialogButtonBox, QDoubleSpinBox
)
from PySide6.QtCore import Qt, QSettings
import httpx
from app.clients.api_client import ApiClient
from app.core.auth import current_session
from app.core.config import settings
from app.utils.audit_logger import AuditLogger
from app.utils.commission_engine import CommissionEngine
from app.ui.sale_exchange_dialog import SaleExchangeDialog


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

    def __init__(self, api_base_url: str, bus=None, go_home_callback=None):
        super().__init__()
        self.setObjectName("SalesHistoryPage")
        self.client = ApiClient(api_base_url)
        self._db_path = settings.db_file_path
        self.bus = bus
        self.go_home_callback = go_home_callback
        self.settings = QSettings("Fthec_Sistemas", "GlobusERP")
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
        
        actions.addWidget(self.btn_cancel)
        actions.addWidget(self.btn_exchange)
        actions.addWidget(self.btn_commissions)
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
                self.table.setItem(row, 1, QTableWidgetItem(s.get("created_at", "---")[:19]))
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
            grade = f"{size or '-'} / {color or '-'}" if size or color else "-"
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
                
                QMessageBox.information(self, "Sucesso", f"Venda #{sale_id} cancelada com sucesso!")
            except Exception as e:
                QMessageBox.critical(self, "Erro", f"Falha ao cancelar: {e}")
