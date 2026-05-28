from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QCheckBox,
)
import random


class ProductDialog(QDialog):
    def __init__(
        self,
        parent=None,
        title: str = "Produto",
        name: str = "",
        sku: str = "",
        price: float = 0.0,
        cost_price: float = 0.0,
        stock_qty: int = 0,
        min_stock: int = 0,
        photo_path: str = "",
        grade: str = "",
        color: str = "",
        barcode: str = "",
        has_grade: bool = False,
        size_qty_map: str = "",
        color_qty_map: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(title)

        layout = QVBoxLayout(self)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Nome:"))
        self.ed_name = QLineEdit()
        self.ed_name.setText(name)
        row1.addWidget(self.ed_name)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("SKU:"))
        self.ed_sku = QLineEdit()
        self.ed_sku.setText(sku)
        row2.addWidget(self.ed_sku)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Preço venda:"))
        self.ed_price = QLineEdit()
        self.ed_price.setText(str(price))
        row3.addWidget(self.ed_price)

        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Preço custo:"))
        self.ed_cost_price = QLineEdit()
        self.ed_cost_price.setText(str(cost_price))
        row4.addWidget(self.ed_cost_price)

        row5 = QHBoxLayout()
        row5.addWidget(QLabel("Estoque atual:"))
        self.ed_stock_qty = QLineEdit()
        self.ed_stock_qty.setText(str(stock_qty))
        row5.addWidget(self.ed_stock_qty)

        row6 = QHBoxLayout()
        row6.addWidget(QLabel("Estoque mínimo:"))
        self.ed_min_stock = QLineEdit()
        self.ed_min_stock.setText(str(min_stock))
        row6.addWidget(self.ed_min_stock)

        row7 = QHBoxLayout()
        row7.addWidget(QLabel("Grade:"))
        self.ed_grade = QLineEdit()
        self.ed_grade.setText(grade or "")
        row7.addWidget(self.ed_grade)

        row8 = QHBoxLayout()
        row8.addWidget(QLabel("Cor:"))
        self.ed_color = QLineEdit()
        self.ed_color.setText(color or "")
        row8.addWidget(self.ed_color)

        row8b = QHBoxLayout()
        row8b.addWidget(QLabel("Código barras:"))
        self.ed_barcode = QLineEdit()
        self.ed_barcode.setText(barcode or "")
        row8b.addWidget(self.ed_barcode)
        btn_generate_barcode = QPushButton("Gerar")
        btn_generate_barcode.clicked.connect(self._generate_barcode)
        row8b.addWidget(btn_generate_barcode)

        row9 = QHBoxLayout()
        row9.addWidget(QLabel("Foto:"))
        self.ed_photo_path = QLineEdit()
        self.ed_photo_path.setText(photo_path or "")
        row9.addWidget(self.ed_photo_path)
        btn_browse = QPushButton("Selecionar...")
        btn_browse.clicked.connect(self._choose_photo)
        row9.addWidget(btn_browse)

        row10 = QHBoxLayout()
        self.ck_has_grade = QCheckBox("Tem grade")
        self.ck_has_grade.setChecked(bool(has_grade))
        row10.addWidget(self.ck_has_grade)
        row10.addStretch(1)

        row11 = QHBoxLayout()
        row11.addWidget(QLabel("Qtd por tamanho:"))
        self.ed_size_qty_map = QLineEdit()
        self.ed_size_qty_map.setText(size_qty_map or "")
        self.ed_size_qty_map.setPlaceholderText("Ex: P=10,M=8,G=4")
        row11.addWidget(self.ed_size_qty_map)

        row12 = QHBoxLayout()
        row12.addWidget(QLabel("Qtd por cor:"))
        self.ed_color_qty_map = QLineEdit()
        self.ed_color_qty_map.setText(color_qty_map or "")
        self.ed_color_qty_map.setPlaceholderText("Ex: Preto=7,Azul=9")
        row12.addWidget(self.ed_color_qty_map)

        btns = QHBoxLayout()
        btn_ok = QPushButton("Salvar")
        btn_cancel = QPushButton("Cancelar")
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(btn_ok)
        btns.addWidget(btn_cancel)

        layout.addLayout(row1)
        layout.addLayout(row2)
        layout.addLayout(row3)
        layout.addLayout(row4)
        layout.addLayout(row5)
        layout.addLayout(row6)
        layout.addLayout(row7)
        layout.addLayout(row8)
        layout.addLayout(row8b)
        layout.addLayout(row9)
        layout.addLayout(row10)
        layout.addLayout(row11)
        layout.addLayout(row12)
        layout.addLayout(btns)

    def _choose_photo(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar foto do produto",
            "",
            "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if file_path:
            self.ed_photo_path.setText(file_path)

    @staticmethod
    def _ean13_check_digit(base12: str) -> str:
        total = 0
        for idx, ch in enumerate(base12):
            n = int(ch)
            total += n if (idx % 2 == 0) else n * 3
        digit = (10 - (total % 10)) % 10
        return str(digit)

    def _generate_barcode(self):
        base12 = "".join(str(random.randint(0, 9)) for _ in range(12))
        self.ed_barcode.setText(base12 + self._ean13_check_digit(base12))

    @staticmethod
    def _to_float(text: str, default: float = 0.0) -> float:
        value = (text or "").strip().replace(",", ".")
        try:
            return float(value)
        except Exception:
            return default

    @staticmethod
    def _to_int(text: str, default: int = 0) -> int:
        try:
            return int(float((text or "").strip().replace(",", ".")))
        except Exception:
            return default

    def values(self):
        return {
            "name": self.ed_name.text().strip(),
            "sku": self.ed_sku.text().strip() or None,
            "price": self._to_float(self.ed_price.text(), 0.0),
            "cost_price": self._to_float(self.ed_cost_price.text(), 0.0),
            "stock_qty": self._to_int(self.ed_stock_qty.text(), 0),
            "min_stock": self._to_int(self.ed_min_stock.text(), 0),
            "grade": self.ed_grade.text().strip() or None,
            "color": self.ed_color.text().strip() or None,
            "barcode": self.ed_barcode.text().strip() or None,
            "has_grade": self.ck_has_grade.isChecked(),
            "size_qty_map": self.ed_size_qty_map.text().strip() or None,
            "color_qty_map": self.ed_color_qty_map.text().strip() or None,
            "photo_path": self.ed_photo_path.text().strip() or None,
        }
