import sqlite3
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialog,
    QFormLayout, QComboBox, QAbstractItemView, QCheckBox
)
from PySide6.QtCore import Qt
from app.core.config import settings


PERSON_TYPES = [
    "Cliente",
    "Fornecedor",
    "Prestador de Serviço",
    "Funcionário",
]


def _money(value) -> str:
    return f"R$ {float(value or 0.0):,.2f}"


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
        self.chk_manager = QCheckBox("É gerente")
        self.chk_manager.setChecked(bool(is_manager))

        lay.addRow("Tipo:", self.cmb_type)
        lay.addRow("Nome:", self.inp_name)
        lay.addRow("Telefone:", self.inp_phone)
        lay.addRow("E-mail:", self.inp_email)
        lay.addRow("Documento:", self.inp_doc)
        lay.addRow("", self.chk_manager)

        btn_save = QPushButton("Salvar")
        btn_save.clicked.connect(self.accept)
        lay.addRow(btn_save)

    def values(self):
        return {
            "person_type": self.cmb_type.currentText().strip(),
            "name": self.inp_name.text().strip(),
            "phone": self.inp_phone.text().strip(),
            "email": self.inp_email.text().strip(),
            "document": self.inp_doc.text().strip(),
            "is_manager": 1 if self.chk_manager.isChecked() else 0,
        }


class CustomersWindow(QWidget):
    def __init__(self, api_base_url=""):
        super().__init__()
        self.setWindowTitle("Pessoas - Cadastro Geral")
        self.resize(980, 620)
        self._db_path = settings.db_file_path
        self.check_db()
        self.init_ui()
        self.load_data()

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
                is_manager INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        try:
            conn.execute("SELECT is_manager FROM people LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE people ADD COLUMN is_manager INTEGER NOT NULL DEFAULT 0")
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
        btn_delete = QPushButton("Excluir")
        btn_delete.clicked.connect(self.delete_selected)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_data)

        tools.addWidget(btn_new)
        tools.addWidget(btn_edit)
        tools.addWidget(btn_delete)
        tools.addWidget(btn_refresh)
        layout.addLayout(tools)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Tipo", "Nome", "Telefone", "E-mail", "Documento", "Gerente", "Vales ativos"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self.edit_selected)
        layout.addWidget(self.table)

    def _current_id(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        return int(self.table.item(row, 0).text())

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
                where.append("(p.name LIKE ? OR p.phone LIKE ? OR p.email LIKE ? OR p.document LIKE ?)")
                like = f"%{q}%"
                params.extend([like, like, like, like])

            sql = """
                SELECT
                    p.id,
                    p.person_type,
                    p.name,
                    p.phone,
                    p.email,
                    p.document,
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
                  FROM people p
            """
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY p.name ASC"

            rows = conn.execute(sql, params).fetchall()
            conn.close()

            for row_data in rows:
                r = self.table.rowCount()
                self.table.insertRow(r)
                for i, val in enumerate(row_data):
                    item = QTableWidgetItem(str(val or ""))
                    if i == 0:
                        item.setTextAlignment(Qt.AlignCenter)
                    if i == 6:
                        item.setText("Sim" if str(val) in ("1", "True", "true") else "Não")
                        item.setTextAlignment(Qt.AlignCenter)
                    if i == 7:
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
            conn.execute(
                "INSERT INTO people (person_type, name, phone, email, document, is_manager) VALUES (?,?,?,?,?,?)",
                (
                    data["person_type"],
                    data["name"],
                    data["phone"],
                    data["email"],
                    data["document"],
                    data["is_manager"],
                ),
            )
            conn.commit()
            conn.close()
            self.load_data()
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
            person_type=self.table.item(row, 1).text(),
            name=self.table.item(row, 2).text(),
            phone=self.table.item(row, 3).text(),
            email=self.table.item(row, 4).text(),
            document=self.table.item(row, 5).text(),
            is_manager=(self.table.item(row, 6).text().strip().lower() == "sim"),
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
                "UPDATE people SET person_type=?, name=?, phone=?, email=?, document=?, is_manager=? WHERE id=?",
                (
                    data["person_type"],
                    data["name"],
                    data["phone"],
                    data["email"],
                    data["document"],
                    data["is_manager"],
                    person_id,
                ),
            )
            conn.commit()
            conn.close()
            self.load_data()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao atualizar: {e}")

    def delete_selected(self):
        person_id = self._current_id()
        if person_id is None:
            QMessageBox.warning(self, "Atenção", "Selecione um cadastro.")
            return
        if QMessageBox.question(self, "Confirmar", "Excluir este cadastro?") != QMessageBox.Yes:
            return
        try:
            conn = sqlite3.connect(self._db_path)
            conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
            conn.commit()
            conn.close()
            self.load_data()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao excluir: {e}")
