import sqlite3
from datetime import datetime
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QComboBox, QAbstractItemView, QDoubleSpinBox, QSpinBox,
    QDialogButtonBox,
)
from PySide6.QtCore import Qt, Signal
from app.clients.api_client import ApiClient
from app.core.config import settings


PERSON_TYPES = [
    "Cliente",
    "Fornecedor",
    "Prestador de Serviço",
    "Funcionário",
    "Revendedora",
]
EMPLOYEE_ROLES = ["Caixa", "Gerente"]


def _money(value) -> str:
    return f"R$ {float(value or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _employee_role_label(person_type: str, employee_role: str = "", is_manager=False) -> str:
    if (person_type or "").strip() != "Funcionário":
        return ""
    role = (employee_role or "").strip()
    if role in EMPLOYEE_ROLES:
        return role
    return "Gerente" if str(is_manager) in ("1", "True", "true") else "Caixa"


def _person_prefix(person_type: str, employee_role: str = "", is_manager=False) -> str:
    person_type = (person_type or "").strip()
    if person_type == "Cliente":
        return "CLI"
    if person_type == "Fornecedor":
        return "FOR"
    if person_type == "Prestador de Serviço":
        return "PRE"
    if person_type == "Funcionário":
        role = _employee_role_label(person_type, employee_role, is_manager)
        return "GER" if role == "Gerente" else "CXA"
    if person_type == "Revendedora":
        return "REV"
    return "PES"


def _person_code(person_id, person_type: str, employee_role: str = "", is_manager=False) -> str:
    try:
        numeric_id = int(person_id)
    except (TypeError, ValueError):
        numeric_id = 0
    return f"{_person_prefix(person_type, employee_role, is_manager)}-{numeric_id:06d}"


def _parse_money(value: str) -> float:
    raw = (value or "0").replace("R$", "").replace(".", "").replace(",", ".").strip()
    try:
        return float(raw or 0.0)
    except ValueError:
        return 0.0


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


class PersonDialog(QDialog):
    def __init__(
        self,
        parent=None,
        title="Pessoa",
        person_type="Cliente",
        name="",
        phone="",
        email="",
        document="",
        is_manager=False,
        credit_limit=0.0,
        employee_role="",
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedWidth(420)
        lay = QFormLayout(self)

        self.cmb_type = QComboBox()
        self.cmb_type.addItems(PERSON_TYPES)
        idx = self.cmb_type.findText(person_type)
        self.cmb_type.setCurrentIndex(max(0, idx))

        self.inp_name = QLineEdit(name)
        self.inp_phone = QLineEdit(phone)
        self.inp_email = QLineEdit(email)
        self.inp_doc = QLineEdit(document)
        self.sp_credit_limit = QDoubleSpinBox()
        self.sp_credit_limit.setRange(0.0, 9999999.99)
        self.sp_credit_limit.setDecimals(2)
        self.sp_credit_limit.setSingleStep(50.0)
        self.sp_credit_limit.setPrefix("R$ ")
        self.sp_credit_limit.setValue(float(credit_limit or 0.0))
        self.cmb_employee_role = QComboBox()
        self.cmb_employee_role.addItems(EMPLOYEE_ROLES)
        role = _employee_role_label(person_type, employee_role, is_manager)
        role_idx = self.cmb_employee_role.findText(role)
        self.cmb_employee_role.setCurrentIndex(max(0, role_idx))
        self.cmb_type.currentTextChanged.connect(self._sync_employee_role_visibility)

        lay.addRow("Tipo:", self.cmb_type)
        lay.addRow("Nome:", self.inp_name)
        lay.addRow("Telefone:", self.inp_phone)
        lay.addRow("E-mail:", self.inp_email)
        lay.addRow("Documento:", self.inp_doc)
        lay.addRow("Limite carnê:", self.sp_credit_limit)
        lay.addRow("Função funcionário:", self.cmb_employee_role)
        self._sync_employee_role_visibility(self.cmb_type.currentText())

        btn_save = QPushButton("Salvar")
        btn_save.clicked.connect(self.accept)
        lay.addRow(btn_save)

    def values(self):
        person_type = self.cmb_type.currentText().strip()
        employee_role = self.cmb_employee_role.currentText().strip() if person_type == "Funcionário" else ""
        return {
            "person_type": person_type,
            "name": self.inp_name.text().strip(),
            "phone": self.inp_phone.text().strip(),
            "email": self.inp_email.text().strip(),
            "document": self.inp_doc.text().strip(),
            "credit_limit": float(self.sp_credit_limit.value()),
            "employee_role": employee_role,
            "is_manager": 1 if person_type == "Funcionário" and employee_role == "Gerente" else 0,
        }

    def _sync_employee_role_visibility(self, person_type: str):
        is_employee = (person_type or "").strip() == "Funcionário"
        self.cmb_employee_role.setEnabled(is_employee)
        if is_employee and not self.cmb_employee_role.currentText():
            self.cmb_employee_role.setCurrentIndex(0)


class ConsignmentDialog(QDialog):
    def __init__(self, parent, reseller_id: int, reseller_name: str, api_base_url: str, bus=None):
        super().__init__(parent)
        self.reseller_id = int(reseller_id)
        self.reseller_name = reseller_name
        self.bus = bus
        self._db_path = settings.db_file_path
        self.client = ApiClient(api_base_url)
        self.products: list[dict] = []

        self.setWindowTitle(f"Consignação - {reseller_name}")
        self.resize(900, 560)
        self.init_ui()
        self.load_products()
        self.load_consignments()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title = QLabel(f"Revendedora: {self.reseller_name}")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #111827;")
        layout.addWidget(title)

        form = QFormLayout()
        self.cmb_product = QComboBox()
        self.cmb_product.currentIndexChanged.connect(self._sync_product_fields)
        self.cmb_grade = QComboBox()
        self.cmb_grade.currentIndexChanged.connect(self._sync_qty_limit)
        self.sp_qty = QSpinBox()
        self.sp_qty.setRange(1, 999999)
        self.sp_qty.setValue(1)
        self.sp_unit_price = QDoubleSpinBox()
        self.sp_unit_price.setRange(0.0, 9999999.99)
        self.sp_unit_price.setDecimals(2)
        self.sp_unit_price.setSingleStep(5.0)
        self.sp_unit_price.setPrefix("R$ ")
        self.inp_notes = QLineEdit()
        self.inp_notes.setPlaceholderText("Ex.: coleção, acerto, prazo ou observação")
        form.addRow("Produto:", self.cmb_product)
        form.addRow("Cor / tamanho:", self.cmb_grade)
        form.addRow("Quantidade:", self.sp_qty)
        form.addRow("Valor unitário:", self.sp_unit_price)
        form.addRow("Observação:", self.inp_notes)
        layout.addLayout(form)

        row_actions = QHBoxLayout()
        btn_add = QPushButton("Lançar consignação")
        btn_add.clicked.connect(self.add_consignment)
        btn_return = QPushButton("Registrar devolução")
        btn_return.clicked.connect(self.return_selected)
        btn_sold = QPushButton("Marcar como vendido")
        btn_sold.clicked.connect(self.mark_selected_sold)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.refresh_all)
        row_actions.addWidget(btn_add)
        row_actions.addWidget(btn_return)
        row_actions.addWidget(btn_sold)
        row_actions.addStretch(1)
        row_actions.addWidget(btn_refresh)
        layout.addLayout(row_actions)

        self.lbl_summary = QLabel("Consignado em aberto: 0 itens | R$ 0,00")
        self.lbl_summary.setStyleSheet("font-weight: 700; color: #0f172a;")
        layout.addWidget(self.lbl_summary)

        self.table = QTableWidget(0, 12)
        self.table.setHorizontalHeaderLabels(
            [
                "ID", "Data", "Produto", "SKU", "Grade", "Qtd", "Valor unit.", "Total",
                "Status", "Cliente final", "Telefone", "Observação",
            ]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for col in range(3, self.table.columnCount()):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

    def refresh_all(self):
        self.load_products()
        self.load_consignments()

    def closeEvent(self, event):
        self.client.close()
        super().closeEvent(event)

    def load_products(self):
        try:
            self.products = self.client.list_products()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao carregar produtos:\n{e}")
            self.products = []

        current_product_id = self.cmb_product.currentData()
        self.cmb_product.blockSignals(True)
        self.cmb_product.clear()
        self.cmb_product.addItem("Selecione um produto", None)
        selected_index = 0
        for product in self.products:
            product_id = product.get("id")
            if product_id is None:
                continue
            stock_qty = int(product.get("stock_qty", 0) or 0)
            label = (
                f"{product.get('name') or ''} | SKU {product.get('sku') or '-'} "
                f"| estoque {stock_qty} | R$ {float(product.get('price', 0.0) or 0.0):,.2f}"
            )
            self.cmb_product.addItem(label, int(product_id))
            if current_product_id is not None and int(product_id) == int(current_product_id):
                selected_index = self.cmb_product.count() - 1
        self.cmb_product.setCurrentIndex(selected_index)
        self.cmb_product.blockSignals(False)
        self._sync_product_fields()

    def load_consignments(self):
        self.table.setRowCount(0)
        rows = []
        try:
            conn = sqlite3.connect(self._db_path)
            rows = conn.execute(
                """
                SELECT id, created_at, product_name, product_sku, grade, qty, unit_price, status, notes
                       , COALESCE(final_customer_name, ''), COALESCE(final_customer_phone, '')
                  FROM reseller_consignments
                 WHERE reseller_id = ?
                 ORDER BY id DESC
                """,
                (self.reseller_id,),
            ).fetchall()
            conn.close()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao carregar consignações:\n{e}")
            return

        open_qty = 0
        open_value = 0.0
        for row_data in rows:
            (
                consignment_id, created_at, product_name, product_sku, grade, qty,
                unit_price, status, notes, final_customer_name, final_customer_phone,
            ) = row_data
            qty_int = int(qty or 0)
            unit_value = float(unit_price or 0.0)
            total = qty_int * unit_value
            if (status or "") == "Em consignação":
                open_qty += qty_int
                open_value += total

            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                consignment_id,
                self._format_datetime(created_at),
                product_name,
                product_sku,
                grade,
                qty_int,
                _money(unit_value),
                _money(total),
                status,
                final_customer_name,
                final_customer_phone,
                notes,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value or ""))
                if col in (0, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                if col in (6, 7):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, item)
        self.lbl_summary.setText(f"Consignado em aberto: {open_qty} itens | {_money(open_value)}")

    def _selected_product(self) -> dict | None:
        product_id = self.cmb_product.currentData()
        if product_id is None:
            return None
        for product in self.products:
            if int(product.get("id", 0) or 0) == int(product_id):
                return product
        return None

    def _sync_product_fields(self):
        product = self._selected_product()
        if not product:
            self.sp_qty.setMaximum(999999)
            self.sp_unit_price.setValue(0.0)
            self.cmb_grade.clear()
            self.cmb_grade.setEnabled(False)
            return
        grade_map = _parse_qty_map(product.get("size_qty_map")) or _parse_qty_map(product.get("color_qty_map"))
        self.cmb_grade.blockSignals(True)
        self.cmb_grade.clear()
        if bool(product.get("has_grade")):
            for grade, qty in grade_map.items():
                if int(qty) > 0:
                    self.cmb_grade.addItem(f"{grade} ({qty})", grade)
            self.cmb_grade.setEnabled(True)
        else:
            self.cmb_grade.addItem("Sem cor / tamanho", "")
            self.cmb_grade.setEnabled(False)
        self.cmb_grade.blockSignals(False)
        self._sync_qty_limit()
        self.sp_unit_price.setValue(float(product.get("price", 0.0) or 0.0))

    def _sync_qty_limit(self):
        product = self._selected_product()
        if not product:
            self.sp_qty.setMaximum(999999)
            return
        if bool(product.get("has_grade")):
            grade_map = _parse_qty_map(product.get("size_qty_map")) or _parse_qty_map(product.get("color_qty_map"))
            grade = self.cmb_grade.currentData() or ""
            stock_qty = int(grade_map.get(grade, 0))
        else:
            stock_qty = int(product.get("stock_qty", 0) or 0)
        self.sp_qty.setMaximum(max(1, stock_qty))

    def add_consignment(self):
        product = self._selected_product()
        if not product:
            QMessageBox.warning(self, "Atenção", "Selecione um produto.")
            return
        qty = int(self.sp_qty.value())
        grade = self.cmb_grade.currentData() or ""
        if bool(product.get("has_grade")) and not grade:
            QMessageBox.warning(self, "Cor / tamanho", "Selecione a cor / tamanho do produto.")
            return
        grade_map = _parse_qty_map(product.get("size_qty_map")) or _parse_qty_map(product.get("color_qty_map"))
        stock_qty = int(grade_map.get(grade, 0)) if grade else int(product.get("stock_qty", 0) or 0)
        if qty <= 0:
            QMessageBox.warning(self, "Atenção", "Informe uma quantidade válida.")
            return
        if stock_qty < qty:
            QMessageBox.warning(self, "Estoque", f"Estoque insuficiente. Disponível: {stock_qty}.")
            return

        product_id = int(product["id"])
        unit_price = float(self.sp_unit_price.value())
        now = datetime.now().isoformat()
        grade_label = f" [{grade}]" if grade else ""
        reason = f"CONSIGNAÇÃO REV-{self.reseller_id:06d} - {self.reseller_name}{grade_label}"
        try:
            self.client.adjust_stock(product_id, -qty, reason, grade=grade or None)
            try:
                conn = sqlite3.connect(self._db_path)
                conn.execute(
                    """
                    INSERT INTO reseller_consignments (
                        reseller_id, reseller_name, product_id, product_name, product_sku, grade,
                        qty, unit_price, status, notes, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Em consignação', ?, ?)
                    """,
                    (
                        self.reseller_id,
                        self.reseller_name,
                        product_id,
                        product.get("name") or "",
                        product.get("sku") or "",
                        grade,
                        qty,
                        unit_price,
                        self.inp_notes.text().strip(),
                        now,
                    ),
                )
                conn.commit()
                conn.close()
            except Exception:
                self.client.adjust_stock(product_id, qty, f"ESTORNO {reason}", grade=grade or None)
                raise
            self.inp_notes.clear()
            self._emit_stock_changed()
            self.refresh_all()
            QMessageBox.information(self, "Consignação", "Consignação lançada e estoque baixado.")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao lançar consignação:\n{e}")

    def _current_consignment(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        try:
            consignment_id = int(self.table.item(row, 0).text())
        except Exception:
            return None
        conn = sqlite3.connect(self._db_path)
        data = conn.execute(
            """
            SELECT id, product_id, product_name, grade, qty, unit_price, status
              FROM reseller_consignments
             WHERE id = ? AND reseller_id = ?
            """,
            (consignment_id, self.reseller_id),
        ).fetchone()
        conn.close()
        if not data:
            return None
        return {
            "id": int(data[0]),
            "product_id": int(data[1]),
            "product_name": data[2] or "",
            "grade": data[3] or "",
            "qty": int(data[4] or 0),
            "unit_price": float(data[5] or 0.0),
            "status": data[6] or "",
        }

    def return_selected(self):
        consignment = self._current_consignment()
        if not consignment:
            QMessageBox.warning(self, "Atenção", "Selecione uma consignação.")
            return
        if consignment["status"] != "Em consignação":
            QMessageBox.warning(self, "Consignação", "Só é possível devolver uma consignação em aberto.")
            return
        if QMessageBox.question(
            self,
            "Confirmar devolução",
            f"Devolver {consignment['qty']} item(ns) de {consignment['product_name']} ao estoque?",
        ) != QMessageBox.Yes:
            return
        grade = consignment.get("grade") or ""
        grade_label = f" [{grade}]" if grade else ""
        reason = f"DEVOLUÇÃO CONSIGNAÇÃO REV-{self.reseller_id:06d} - {self.reseller_name}{grade_label}"
        try:
            self.client.adjust_stock(consignment["product_id"], consignment["qty"], reason, grade=grade or None)
            self._close_consignment(consignment["id"], "Devolvido")
            self._emit_stock_changed()
            self.refresh_all()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao registrar devolução:\n{e}")

    def mark_selected_sold(self):
        consignment = self._current_consignment()
        if not consignment:
            QMessageBox.warning(self, "Atenção", "Selecione uma consignação.")
            return
        if consignment["status"] != "Em consignação":
            QMessageBox.warning(self, "Consignação", "Só é possível baixar uma consignação em aberto.")
            return
        customer = self._ask_final_customer()
        if customer is None:
            return
        try:
            customer_id = self._find_or_create_customer(customer["name"], customer["phone"])
            self._close_consignment(
                consignment["id"],
                "Vendido",
                final_customer_id=customer_id,
                final_customer_name=customer["name"],
                final_customer_phone=customer["phone"],
            )
            self._record_customer_purchase(consignment, customer_id, customer["name"])
            self.load_consignments()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao baixar consignação:\n{e}")

    def _ask_final_customer(self) -> dict | None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Cliente final da consignação")
        lay = QFormLayout(dlg)
        inp_name = QLineEdit()
        inp_name.setPlaceholderText("Nome da cliente")
        inp_phone = QLineEdit()
        inp_phone.setPlaceholderText("Telefone")
        lay.addRow("Nome:", inp_name)
        lay.addRow("Telefone:", inp_phone)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return None
        name = inp_name.text().strip()
        phone = inp_phone.text().strip()
        if not name:
            QMessageBox.warning(self, "Cliente final", "Informe o nome da cliente.")
            return None
        return {"name": name, "phone": phone}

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
                self.bus.emit("people_changed", {"action": "created", "id": customer_id, "person_type": "Cliente"})
                self.bus.emit("customers_changed", {"action": "created", "id": customer_id, "person_type": "Cliente"})
            return customer_id
        finally:
            conn.close()

    def _record_customer_purchase(self, consignment: dict, customer_id: int, customer_name: str):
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
                    int(consignment["product_id"]),
                    consignment["product_name"],
                    int(consignment["qty"]),
                    float(consignment.get("unit_price", 0.0) or 0.0) * int(consignment["qty"]),
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _close_consignment(
        self,
        consignment_id: int,
        status: str,
        *,
        final_customer_id: int | None = None,
        final_customer_name: str = "",
        final_customer_phone: str = "",
    ):
        conn = sqlite3.connect(self._db_path)
        closed_at = datetime.now().isoformat()
        conn.execute(
            """
            UPDATE reseller_consignments
               SET status = ?,
                   closed_at = ?,
                   sold_at = CASE WHEN ? = 'Vendido' THEN ? ELSE sold_at END,
                   final_customer_id = ?,
                   final_customer_name = ?,
                   final_customer_phone = ?
             WHERE id = ? AND reseller_id = ?
            """,
            (
                status,
                closed_at,
                status,
                closed_at,
                int(final_customer_id) if final_customer_id is not None else None,
                final_customer_name,
                final_customer_phone,
                int(consignment_id),
                self.reseller_id,
            ),
        )
        conn.commit()
        conn.close()

    def _emit_stock_changed(self):
        if not self.bus:
            return
        if hasattr(self.bus, "emit"):
            self.bus.emit("stock_changed")
            self.bus.emit("products_changed")
        else:
            if hasattr(self.bus, "stock_changed"):
                self.bus.stock_changed.emit()
            if hasattr(self.bus, "products_changed"):
                self.bus.products_changed.emit()

    @staticmethod
    def _format_datetime(value: str | None) -> str:
        try:
            return datetime.fromisoformat(str(value)).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return str(value or "")


class CustomersWindow(QWidget):
    people_changed = Signal(object)

    def __init__(self, api_base_url="", bus=None):
        super().__init__()
        self.setWindowTitle("Pessoas - Cadastro Geral")
        self.resize(980, 620)
        self.bus = bus
        self.api_base_url = api_base_url
        self._db_path = settings.db_file_path
        self.check_db()
        self.init_ui()
        self.load_data()

    def showEvent(self, event):
        super().showEvent(event)
        self.load_data()

    def _notify_people_changed(self, payload: dict):
        self.people_changed.emit(payload)
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("people_changed", payload)
            if (payload.get("person_type") or "").strip() == "Cliente":
                self.bus.emit("customers_changed", payload)

    def check_db(self):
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
        try:
            conn.execute("SELECT credit_limit FROM people LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE people ADD COLUMN credit_limit REAL NOT NULL DEFAULT 0")
        try:
            conn.execute("SELECT employee_role FROM people LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE people ADD COLUMN employee_role TEXT NOT NULL DEFAULT ''")
        try:
            conn.execute("SELECT is_manager FROM people LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE people ADD COLUMN is_manager INTEGER NOT NULL DEFAULT 0")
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
                closed_at TEXT
            )
            """
        )
        try:
            conn.execute("SELECT grade FROM reseller_consignments LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE reseller_consignments ADD COLUMN grade TEXT")
        for column, definition in (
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

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        title = QLabel("Cadastro de Pessoas")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #111827;")
        layout.addWidget(title)

        tools = QHBoxLayout()
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItem("Todos")
        self.cmb_filter.addItems(PERSON_TYPES)
        self.cmb_filter.currentTextChanged.connect(self.load_data)
        tools.addWidget(QLabel("Tipo:"))
        tools.addWidget(self.cmb_filter)

        self.inp_search = QLineEdit()
        self.inp_search.setPlaceholderText("Buscar por nome, telefone, e-mail ou documento...")
        self.inp_search.textChanged.connect(self.load_data)
        tools.addWidget(self.inp_search, 1)

        btn_new = QPushButton("Novo")
        btn_new.clicked.connect(self.create_new)
        btn_edit = QPushButton("Editar")
        btn_edit.clicked.connect(self.edit_selected)
        btn_consignment = QPushButton("Consignação")
        btn_consignment.clicked.connect(self.open_consignment)
        btn_delete = QPushButton("Excluir")
        btn_delete.clicked.connect(self.delete_selected)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_data)

        tools.addWidget(btn_new)
        tools.addWidget(btn_edit)
        tools.addWidget(btn_consignment)
        tools.addWidget(btn_delete)
        tools.addWidget(btn_refresh)
        layout.addLayout(tools)

        self.table = QTableWidget(0, 12)
        self.table.setHorizontalHeaderLabels(
            [
                "Código",
                "ID",
                "Tipo",
                "Nome",
                "Telefone",
                "E-mail",
                "Documento",
                "Limite carnê",
                "Função",
                "Gerente",
                "Vales ativos",
                "Consignado",
            ]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(10, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(11, QHeaderView.ResizeToContents)
        self.table.setColumnHidden(1, True)
        self.table.cellDoubleClicked.connect(self.edit_selected)
        layout.addWidget(self.table)

    def _current_id(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        return int(self.table.item(row, 1).text())

    def load_data(self):
        self.table.setRowCount(0)
        try:
            conn = sqlite3.connect(self._db_path)
            where = []
            params = []

            f = self.cmb_filter.currentText()
            if f and f != "Todos":
                where.append("p.person_type = ?")
                params.append(f)

            q = (self.inp_search.text() or "").strip()
            if q:
                where.append("(p.name LIKE ? OR p.phone LIKE ? OR p.email LIKE ? OR p.document LIKE ? OR CAST(p.id AS TEXT) LIKE ?)")
                like = f"%{q}%"
                params.extend([like, like, like, like, like])
                digits = "".join(ch for ch in q if ch.isdigit())
                if digits:
                    where[-1] = where[-1][:-1] + " OR p.id = ?)"
                    params.append(int(digits))

            sql = """
                SELECT
                    p.id,
                    p.person_type,
                    p.name,
                    p.phone,
                    p.email,
                    p.document,
                    p.credit_limit,
                    p.employee_role,
                    p.is_manager,
                    COALESCE((
                        SELECT SUM(cc.balance)
                          FROM customer_credits cc
                         WHERE cc.status = 'active'
                           AND cc.balance > 0
                           AND (
                                cc.customer_id = p.id
                                OR (
                                    cc.customer_id IS NULL
                                    AND cc.customer_name IS NOT NULL
                                    AND LOWER(TRIM(cc.customer_name)) = LOWER(TRIM(p.name))
                                )
                           )
                    ), 0) AS credit_balance
                    ,
                    COALESCE((
                        SELECT SUM(rc.qty * rc.unit_price)
                          FROM reseller_consignments rc
                         WHERE rc.reseller_id = p.id
                           AND rc.status = 'Em consignação'
                    ), 0) AS consignment_value
                  FROM people p
            """
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY p.name ASC"

            rows = conn.execute(sql, params).fetchall()
            conn.close()

            for row_data in rows:
                (
                    person_id,
                    person_type,
                    name,
                    phone,
                    email,
                    document,
                    credit_limit,
                    employee_role,
                    is_manager,
                    credit_balance,
                    consignment_value,
                ) = row_data
                display_row = [
                    _person_code(person_id, person_type, employee_role, is_manager),
                    person_id,
                    person_type,
                    name,
                    phone,
                    email,
                    document,
                    credit_limit,
                    _employee_role_label(person_type, employee_role, is_manager),
                    is_manager,
                    credit_balance,
                    consignment_value,
                ]
                if q:
                    haystack = " ".join(str(value or "") for value in display_row).casefold()
                    if q.casefold() not in haystack:
                        continue

                r = self.table.rowCount()
                self.table.insertRow(r)
                for i, val in enumerate(display_row):
                    item = QTableWidgetItem(str(val or ""))
                    if i in (0, 1):
                        item.setTextAlignment(Qt.AlignCenter)
                    if i == 7:
                        item.setText(_money(val))
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if i == 9:
                        item.setText("Sim" if str(val) in ("1", "True", "true") else "Não")
                        item.setTextAlignment(Qt.AlignCenter)
                    if i == 10:
                        item.setText(_money(val))
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if i == 11:
                        item.setText(_money(val))
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(r, i, item)
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao carregar pessoas: {e}")

    def create_new(self):
        dlg = PersonDialog(self, title="Nova Pessoa")
        if dlg.exec() != QDialog.Accepted:
            return
        data = dlg.values()
        if not data["name"]:
            QMessageBox.warning(self, "Atenção", "Nome é obrigatório.")
            return
        try:
            conn = sqlite3.connect(self._db_path)
            cur = conn.execute(
                "INSERT INTO people (person_type, name, phone, email, document, credit_limit, employee_role, is_manager) VALUES (?,?,?,?,?,?,?,?)",
                (
                    data["person_type"],
                    data["name"],
                    data["phone"],
                    data["email"],
                    data["document"],
                    data["credit_limit"],
                    data["employee_role"],
                    data["is_manager"],
                ),
            )
            person_id = int(cur.lastrowid)
            conn.commit()
            conn.close()
            self.load_data()
            self._notify_people_changed({"action": "created", "id": person_id, "person_type": data["person_type"]})
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao salvar: {e}")

    def edit_selected(self):
        person_id = self._current_id()
        if person_id is None:
            QMessageBox.warning(self, "Atenção", "Selecione um cadastro.")
            return
        row = self.table.currentRow()
        dlg = PersonDialog(
            self,
            title=f"Editar Pessoa #{person_id}",
            person_type=self.table.item(row, 2).text(),
            name=self.table.item(row, 3).text(),
            phone=self.table.item(row, 4).text(),
            email=self.table.item(row, 5).text(),
            document=self.table.item(row, 6).text(),
            credit_limit=_parse_money(self.table.item(row, 7).text()),
            employee_role=self.table.item(row, 8).text(),
            is_manager=(self.table.item(row, 9).text().strip().lower() == "sim"),
        )
        if dlg.exec() != QDialog.Accepted:
            return
        data = dlg.values()
        if not data["name"]:
            QMessageBox.warning(self, "Atenção", "Nome é obrigatório.")
            return
        try:
            conn = sqlite3.connect(self._db_path)
            conn.execute(
                "UPDATE people SET person_type=?, name=?, phone=?, email=?, document=?, credit_limit=?, employee_role=?, is_manager=? WHERE id=?",
                (
                    data["person_type"],
                    data["name"],
                    data["phone"],
                    data["email"],
                    data["document"],
                    data["credit_limit"],
                    data["employee_role"],
                    data["is_manager"],
                    person_id,
                ),
            )
            conn.commit()
            conn.close()
            self.load_data()
            self._notify_people_changed({"action": "updated", "id": person_id, "person_type": data["person_type"]})
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao atualizar: {e}")

    def open_consignment(self):
        person_id = self._current_id()
        if person_id is None:
            QMessageBox.warning(self, "Atenção", "Selecione uma revendedora.")
            return
        row = self.table.currentRow()
        person_type = self.table.item(row, 2).text() if row >= 0 else ""
        person_name = self.table.item(row, 3).text() if row >= 0 else ""
        if person_type != "Revendedora":
            QMessageBox.warning(self, "Consignação", "Altere o tipo da pessoa para Revendedora antes de lançar consignação.")
            return
        dlg = ConsignmentDialog(self, person_id, person_name, self.api_base_url, bus=self.bus)
        dlg.exec()
        self.load_data()

    def delete_selected(self):
        person_id = self._current_id()
        if person_id is None:
            QMessageBox.warning(self, "Atenção", "Selecione um cadastro.")
            return
        if self._has_open_consignments(person_id):
            QMessageBox.warning(
                self,
                "Consignação em aberto",
                "Esta revendedora possui consignação em aberto. Devolva ou marque como vendido antes de excluir.",
            )
            return
        if QMessageBox.question(self, "Confirmar", "Excluir este cadastro?") != QMessageBox.Yes:
            return
        try:
            row = self.table.currentRow()
            person_type = self.table.item(row, 2).text() if row >= 0 and self.table.item(row, 2) else ""
            conn = sqlite3.connect(self._db_path)
            conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
            conn.commit()
            conn.close()
            self.load_data()
            self._notify_people_changed({"action": "deleted", "id": person_id, "person_type": person_type})
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao excluir: {e}")

    def _has_open_consignments(self, person_id: int) -> bool:
        conn = sqlite3.connect(self._db_path)
        try:
            row = conn.execute(
                """
                SELECT COUNT(*)
                  FROM reseller_consignments
                 WHERE reseller_id = ? AND status = 'Em consignação'
                """,
                (int(person_id),),
            ).fetchone()
            return int(row[0] or 0) > 0 if row else False
        finally:
            conn.close()
