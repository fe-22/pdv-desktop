from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QLineEdit,
    QPushButton,
    QMessageBox,
)


class StockDialog(QDialog):
    def __init__(self, parent=None, *, product_name: str, mode: str = "adjustment"):
        super().__init__(parent)
        self.mode = mode
        if self.mode == "entry":
            self.setWindowTitle(f"Entrada de estoque - {product_name}")
        else:
            self.setWindowTitle(f"Ajustar estoque - {product_name}")
        self.setModal(True)

        layout = QVBoxLayout(self)

        if self.mode == "entry":
            layout.addWidget(QLabel("Quantidade de entrada"))
        else:
            layout.addWidget(QLabel("Quantidade (use negativo para saída)"))
        self.spin_qty = QSpinBox()
        if self.mode == "entry":
            self.spin_qty.setRange(1, 1_000_000)
            self.spin_qty.setValue(1)
        else:
            self.spin_qty.setRange(-1_000_000, 1_000_000)
            self.spin_qty.setValue(0)
        layout.addWidget(self.spin_qty)

        layout.addWidget(QLabel("Motivo"))
        self.txt_reason = QLineEdit()
        self.txt_reason.setText("Compra / Entrada" if self.mode == "entry" else "Ajuste")
        layout.addWidget(self.txt_reason)

        buttons = QHBoxLayout()
        btn_cancel = QPushButton("Cancelar")
        btn_ok = QPushButton("Aplicar")

        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_ok)

        buttons.addStretch(1)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_ok)

        layout.addLayout(buttons)

    def _on_ok(self):
        if self.spin_qty.value() == 0:
            QMessageBox.warning(self, "Atenção", "Quantidade não pode ser zero.")
            return
        self.accept()

    def values(self) -> tuple[int, str]:
        default_reason = "Compra / Entrada" if self.mode == "entry" else "Ajuste"
        return self.spin_qty.value(), self.txt_reason.text().strip() or default_reason
