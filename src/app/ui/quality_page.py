from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame, QGridLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QDialog, QFormLayout, QLineEdit,
    QComboBox, QDialogButtonBox, QMessageBox, QScrollArea
)
from PySide6.QtCore import Qt, QDate


class QualityPage(QWidget):
    """Mantém o nome da classe para compatibilidade, mas agora é Contas a Pagar/Receber."""
    def __init__(self, bus=None):
        super().__init__()
        self.bus = bus
        self.init_ui()

    def init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        header = QLabel("FINANCEIRO OPERACIONAL - CONTAS A PAGAR E RECEBER")
        header.setStyleSheet("font-size: 20px; font-weight: bold; color: #22c55e;")
        layout.addWidget(header)

        action_row = QHBoxLayout()
        btn_payable = self.make_action_btn("Nova Conta a Pagar")
        btn_payable.clicked.connect(self.open_payable_dialog)
        action_row.addWidget(btn_payable)
        btn_receivable = self.make_action_btn("Nova Conta a Receber")
        btn_receivable.clicked.connect(self.open_receivable_dialog)
        action_row.addWidget(btn_receivable)
        action_row.addStretch()
        layout.addLayout(action_row)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)
        kpi_grid.addWidget(self.make_kpi_card("Pagar Hoje", "R$ 12.480,00", "#ef4444"), 0, 0)
        kpi_grid.addWidget(self.make_kpi_card("Receber Hoje", "R$ 18.950,00", "#22c55e"), 0, 1)
        kpi_grid.addWidget(self.make_kpi_card("Pagar Vencidas", "R$ 3.200,00", "#f59e0b"), 1, 0)
        kpi_grid.addWidget(self.make_kpi_card("Saldo Previsto", "R$ 41.730,00", "#0ea5e9"), 1, 1)
        layout.addLayout(kpi_grid)

        layout.addWidget(self.make_payable_table())
        layout.addWidget(self.make_receivable_table())
        layout.addStretch()

        scroll.setWidget(content)
        root_layout.addWidget(scroll)

    def make_action_btn(self, text):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            "background-color: #0f766e; color: white; font-weight: bold; "
            "border: 1px solid #115e59; border-radius: 6px; padding: 8px 12px;"
        )
        return btn

    def make_kpi_card(self, title, value, color):
        frame = QFrame()
        frame.setMinimumHeight(120)
        frame.setStyleSheet(
            f"background-color: #1f2937; border-left: 5px solid {color}; "
            "border-radius: 6px;"
        )
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("font-size: 12px; color: #9ca3af;")
        lbl_value = QLabel(value)
        lbl_value.setStyleSheet("font-size: 24px; font-weight: bold; color: #f9fafb;")
        lbl_value.setMinimumHeight(34)
        lbl_value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lay.addWidget(lbl_title)
        lay.addWidget(lbl_value)
        return frame

    def make_payable_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Contas a Pagar"))
        table = QTableWidget(0, 6)
        self.payable_table = table
        table.setMinimumHeight(220)
        table.setHorizontalHeaderLabels(["Vencimento", "Fornecedor", "Categoria", "Valor", "Status", "Obs."])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.append_row(table, ["2026-05-23", "Posto BR Centro", "Combustível", "R$ 2.940,00", "Aberta", "Frota"])
        self.append_row(table, ["2026-05-25", "Auto Peças Alfa", "Manutenção", "R$ 1.280,00", "Aberta", "Freios"])
        lay.addWidget(table)
        return frame

    def make_receivable_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Contas a Receber"))
        table = QTableWidget(0, 6)
        self.receivable_table = table
        table.setMinimumHeight(220)
        table.setHorizontalHeaderLabels(["Vencimento", "Cliente", "Categoria", "Valor", "Status", "Obs."])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.append_row(table, ["2026-05-24", "Cliente ACME", "Serviço", "R$ 8.500,00", "Em aberto", "Contrato mensal"])
        self.append_row(table, ["2026-05-30", "Cliente Beta", "Entrega", "R$ 4.920,00", "Em aberto", "Rota interior"])
        lay.addWidget(table)
        return frame

    def open_payable_dialog(self):
        self.open_financial_dialog(kind="pagar")

    def open_receivable_dialog(self):
        self.open_financial_dialog(kind="receber")

    def open_financial_dialog(self, kind):
        dialog = QDialog(self)
        dialog.setWindowTitle("Nova Conta a Pagar" if kind == "pagar" else "Nova Conta a Receber")
        form = QFormLayout(dialog)

        inp_due = QLineEdit(QDate.currentDate().toString("yyyy-MM-dd"))
        inp_party = QLineEdit()
        inp_category = QComboBox()
        inp_category.setEditable(True)
        inp_category.addItems(["Combustível", "Manutenção", "Imposto", "Serviço", "Entrega", "Outros"])
        inp_value = QLineEdit()
        inp_status = QComboBox()
        inp_status.addItems(["Aberta", "Em aberto", "Paga", "Recebida", "Atrasada"])
        inp_obs = QLineEdit()

        form.addRow("Vencimento:", inp_due)
        form.addRow("Fornecedor/Cliente:", inp_party)
        form.addRow("Categoria:", inp_category)
        form.addRow("Valor:", inp_value)
        form.addRow("Status:", inp_status)
        form.addRow("Observação:", inp_obs)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        party = inp_party.text().strip()
        value = inp_value.text().strip()
        if not party or not value:
            QMessageBox.warning(self, "Dados obrigatórios", "Informe parceiro e valor.")
            return

        row = [
            inp_due.text().strip() or "-",
            party,
            inp_category.currentText().strip() or "-",
            f"R$ {value}" if not value.startswith("R$") else value,
            inp_status.currentText(),
            inp_obs.text().strip() or "-",
        ]
        target = self.payable_table if kind == "pagar" else self.receivable_table
        self.append_row(target, row)

    @staticmethod
    def append_row(table, values):
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            table.setItem(row, col, QTableWidgetItem(str(value)))
