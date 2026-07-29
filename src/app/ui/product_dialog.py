from __future__ import annotations

import random

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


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
        category: str = "",
        brand: str = "",
        collection: str = "",
        attributes: str = "",
        grade: str = "",
        color: str = "",
        barcode: str = "",
        has_grade: bool = False,
        size_qty_map: str = "",
        color_qty_map: str = "",
        ncm_code: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("ProductDialog")
        self.resize(1180, 820)
        self.setMinimumSize(1060, 700)

        self.setStyleSheet("""
            QDialog#ProductDialog {
                background-color: #020617;
                color: #e5e7eb;
            }
            QDialog#ProductDialog QLabel {
                color: #e5e7eb;
                background: transparent;
            }
            QFrame#ProductCard {
                background: #0f172a;
                border: 1px solid #1e293b;
                border-radius: 18px;
            }
            QLabel#SectionTitle {
                color: #38bdf8;
                font-size: 14px;
                font-weight: 800;
            }
            QLabel#MutedText {
                color: #94a3b8;
                font-size: 12px;
            }
            QLabel#HeroTitle {
                color: #f8fafc;
                font-size: 28px;
                font-weight: 900;
            }
            QLineEdit {
                background-color: #020617;
                color: #f8fafc;
                border: 1px solid #334155;
                border-radius: 18px;
                min-height: 30px;
                padding: 4px 13px;
                selection-background-color: #0ea5e9;
                selection-color: #ffffff;
                placeholder-text-color: #64748b;
            }
            QLineEdit:focus {
                border: 1px solid #38bdf8;
            }
            QCheckBox {
                color: #f8fafc;
                font-weight: 700;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #475569;
                border-radius: 4px;
                background: #020617;
            }
            QCheckBox::indicator:checked {
                background: #0ea5e9;
                border: 1px solid #38bdf8;
            }
            QPushButton {
                background-color: #0ea5e9;
                color: #ffffff;
                border: none;
                border-radius: 18px;
                padding: 9px 18px;
                font-weight: 800;
            }
            QPushButton:hover {
                background-color: #0284c7;
            }
            QPushButton#SecondaryButton {
                background-color: #111827;
                color: #cbd5e1;
                border: 1px solid #334155;
            }
            QPushButton#SecondaryButton:hover {
                background-color: #1e293b;
                color: #f8fafc;
            }
            QPushButton#GhostButton {
                background-color: #082f49;
                color: #bae6fd;
                border: 1px solid #075985;
            }
            QTableWidget {
                background-color: #020617;
                color: #e5e7eb;
                border: 1px solid #334155;
                border-radius: 14px;
                gridline-color: #1e293b;
                alternate-background-color: #0b1220;
            }
            QTableWidget::item {
                padding: 6px;
            }
            QTableWidget::item:selected {
                background: #0ea5e9;
                color: #ffffff;
            }
            QHeaderView::section {
                background-color: #111827;
                color: #bae6fd;
                border: none;
                border-bottom: 1px solid #334155;
                padding: 8px;
                font-weight: 900;
            }
            QSpinBox {
                background-color: #020617;
                color: #f8fafc;
                border: 1px solid #334155;
                border-radius: 12px;
                min-height: 24px;
                padding: 2px 8px;
            }
            QScrollArea {
                background: transparent;
                border: none;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_label = QLabel(title or "Produto")
        title_label.setObjectName("HeroTitle")
        header.addWidget(title_label)
        header.addStretch(1)
        btn_cancel = QPushButton("Voltar")
        btn_cancel.setObjectName("SecondaryButton")
        btn_save = QPushButton("Salvar")
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        header.addWidget(btn_cancel)
        header.addWidget(btn_save)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 0, 12)
        body.setSpacing(12)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(self._build_identity_card(name, sku, barcode, ncm_code, category, brand, collection, attributes), 3)
        top.addWidget(self._build_photo_card(photo_path), 1)
        body.addLayout(top)

        body.addWidget(self._build_prices_card(price, cost_price, stock_qty, min_stock))
        body.addWidget(self._build_variants_card(has_grade, size_qty_map or color_qty_map or grade or color))

        self.ck_has_grade.toggled.connect(self._sync_grade_enabled)
        self.tbl_variants.itemChanged.connect(lambda *_: self._sync_stock_total())
        self._sync_grade_enabled(self.ck_has_grade.isChecked())
        self._sync_stock_total()

    def _build_identity_card(
        self,
        name: str,
        sku: str,
        barcode: str,
        ncm_code: str,
        category: str,
        brand: str,
        collection: str,
        attributes: str,
    ) -> QFrame:
        card = self._card()
        layout = QGridLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setHorizontalSpacing(18)
        layout.setVerticalSpacing(8)

        self.ed_name = self._field(name)
        self.ed_name.setPlaceholderText("Descrição do produto")
        self.ed_sku = self._field(sku)
        self.ed_sku.setPlaceholderText("SKU")
        self.ed_barcode = self._field(barcode or "")
        self.ed_barcode.setPlaceholderText("Código de barras")
        self.ed_ncm = self._field(ncm_code or "")
        self.ed_ncm.setPlaceholderText("NCM")
        self.ed_category = self._field(category or "")
        self.ed_category.setPlaceholderText("Categoria")
        self.ed_brand = self._field(brand or "")
        self.ed_brand.setPlaceholderText("Marca")
        self.ed_collection = self._field(collection or "")
        self.ed_collection.setPlaceholderText("Coleção")
        self.ed_attributes = self._field(attributes or "")
        self.ed_attributes.setPlaceholderText("Atributos separados por vírgula")

        btn_generate_barcode = QPushButton("Gerar")
        btn_generate_barcode.setObjectName("GhostButton")
        btn_generate_barcode.setFixedWidth(96)
        btn_generate_barcode.clicked.connect(self._generate_barcode)

        layout.addWidget(self._label("Descrição"), 0, 0, 1, 2)
        layout.addWidget(self.ed_name, 1, 0, 1, 2)
        layout.addWidget(self._label("SKU"), 2, 0)
        layout.addWidget(self._label("NCM"), 2, 1)
        layout.addWidget(self.ed_sku, 3, 0)
        layout.addWidget(self.ed_ncm, 3, 1)
        layout.addWidget(self._label("Código de barras"), 4, 0, 1, 2)
        barcode_row = QHBoxLayout()
        barcode_row.addWidget(self.ed_barcode, 1)
        barcode_row.addWidget(btn_generate_barcode)
        layout.addLayout(barcode_row, 5, 0, 1, 2)
        layout.addWidget(self._label("Categoria"), 6, 0)
        layout.addWidget(self._label("Marca"), 6, 1)
        layout.addWidget(self.ed_category, 7, 0)
        layout.addWidget(self.ed_brand, 7, 1)
        layout.addWidget(self._label("Coleção"), 8, 0)
        layout.addWidget(self._label("Atributos"), 8, 1)
        layout.addWidget(self.ed_collection, 9, 0)
        layout.addWidget(self.ed_attributes, 9, 1)
        return card

    def _build_photo_card(self, photo_path: str) -> QFrame:
        card = self._card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        self.photo_preview = QLabel("+")
        self.photo_preview.setAlignment(Qt.AlignCenter)
        self.photo_preview.setMinimumHeight(130)
        self.photo_preview.setStyleSheet("""
            QLabel {
                color: #38bdf8;
                font-size: 48px;
                font-weight: 300;
                border: 1px dashed #38bdf8;
                border-radius: 16px;
                background: #020617;
            }
        """)
        layout.addWidget(self.photo_preview, 1)

        self.ed_photo_path = self._field(photo_path or "")
        self.ed_photo_path.setPlaceholderText("Caminho da foto")
        self.ed_photo_path.textChanged.connect(self._refresh_photo_preview)
        layout.addWidget(self.ed_photo_path)

        btn_browse = QPushButton("Selecionar foto")
        btn_browse.setObjectName("GhostButton")
        btn_browse.clicked.connect(self._choose_photo)
        layout.addWidget(btn_browse)
        self._refresh_photo_preview()
        return card

    def _build_prices_card(self, price: float, cost_price: float, stock_qty: int, min_stock: int) -> QFrame:
        card = self._card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 34, 16)
        layout.setSpacing(10)

        title = QLabel("Preços")
        title.setStyleSheet("font-size: 16px; font-weight: 900; color: #e5e7eb;")
        layout.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.ed_cost_price = self._price_field(cost_price, money=True)
        self.ed_price = self._price_field(price, money=True)
        self.ed_min_stock = self._price_field(min_stock)
        self.ed_stock_qty = self._price_field(stock_qty)
        row.addWidget(self._price_box("Preço Custo", self.ed_cost_price))
        row.addWidget(self._price_box("Preço Venda", self.ed_price))
        row.addWidget(self._price_box("Estoque Mínimo", self.ed_min_stock))
        row.addWidget(self._price_box("Estoque Atual", self.ed_stock_qty))
        layout.addLayout(row)
        return card

    def _build_variants_card(self, has_grade: bool, raw_qty_map: str) -> QFrame:
        card = self._card()
        self.variants_card = card
        card.setMinimumHeight(360)
        card.setMaximumHeight(360)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.ck_has_grade = QCheckBox("Controlar estoque por cor e tamanho")
        self.ck_has_grade.setChecked(bool(has_grade))
        header.addWidget(self.ck_has_grade)
        header.addStretch(1)
        self.lbl_grade_total = QLabel("Total da grade: 0")
        self.lbl_grade_total.setStyleSheet("color: #22d3ee; font-weight: 900;")
        header.addWidget(self.lbl_grade_total)
        layout.addLayout(header)

        self.grade_helper = QLabel("Monte a grade com as cores e tamanhos. Cada linha vira uma posição de estoque, como Preto / M.")
        self.grade_helper.setObjectName("MutedText")
        layout.addWidget(self.grade_helper)

        self.grade_builder_widget = QWidget()
        builder = QHBoxLayout(self.grade_builder_widget)
        builder.setContentsMargins(0, 0, 0, 0)
        self.ed_colors = self._field("")
        self.ed_colors.setPlaceholderText("Cores: Preto, Branco, Azul")
        self.ed_sizes = self._field("")
        self.ed_sizes.setPlaceholderText("Tamanhos: PP, P, M, G, GG")
        btn_build = QPushButton("Montar grade")
        btn_build.setObjectName("GhostButton")
        btn_add = QPushButton("Adicionar linha")
        btn_add.setObjectName("GhostButton")
        btn_remove = QPushButton("Remover linha")
        btn_remove.setObjectName("SecondaryButton")
        btn_build.clicked.connect(self._build_variants_from_inputs)
        btn_add.clicked.connect(lambda: self._add_variant_row("", "", 0))
        btn_remove.clicked.connect(self._remove_selected_variant)
        builder.addWidget(self.ed_colors, 2)
        builder.addWidget(self.ed_sizes, 2)
        builder.addWidget(btn_build)
        builder.addWidget(btn_add)
        builder.addWidget(btn_remove)
        layout.addWidget(self.grade_builder_widget)

        self.tbl_variants = QTableWidget(0, 3)
        self.tbl_variants.setMinimumHeight(185)
        self.tbl_variants.setMaximumHeight(220)
        self.tbl_variants.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.tbl_variants.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.tbl_variants.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tbl_variants.setHorizontalHeaderLabels(["Cor", "Tamanho", "Estoque"])
        self.tbl_variants.setAlternatingRowColors(True)
        self.tbl_variants.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_variants.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_variants.verticalHeader().setVisible(False)
        self.tbl_variants.verticalHeader().setDefaultSectionSize(42)
        self.tbl_variants.verticalHeader().setMinimumSectionSize(42)
        self.tbl_variants.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl_variants.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_variants.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.tbl_variants.setColumnWidth(2, 130)
        layout.addWidget(self.tbl_variants)

        self._load_variants(raw_qty_map)
        return card

    @staticmethod
    def _card() -> QFrame:
        card = QFrame()
        card.setObjectName("ProductCard")
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        return card

    @staticmethod
    def _field(value: str) -> QLineEdit:
        field = QLineEdit()
        field.setText(str(value or ""))
        return field

    @staticmethod
    def _price_field(value, *, money: bool = False) -> QLineEdit:
        field = QLineEdit()
        field.setAlignment(Qt.AlignCenter)
        if money:
            field.setText(f"{float(value or 0):.2f}".replace(".", ","))
        else:
            field.setText(str(int(float(value or 0))))
        field.setMinimumHeight(42)
        field.setStyleSheet("""
            QLineEdit {
                color: #f8fafc;
                font-size: 22px;
                font-weight: 900;
                border-radius: 16px;
            }
        """)
        return field

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    def _price_box(self, title: str, field: QLineEdit) -> QFrame:
        box = QFrame()
        box.setStyleSheet("""
            QFrame {
                background: #020617;
                border: 1px solid #0ea5e9;
                border-radius: 18px;
            }
        """)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        layout.addWidget(label)
        layout.addWidget(field)
        return box

    def _load_variants(self, raw_qty_map: str | None) -> None:
        qty_map = self._parse_qty_map(raw_qty_map)
        colors: list[str] = []
        sizes: list[str] = []
        for key, qty in qty_map.items():
            color, size = self._split_variant_key(key)
            self._add_variant_row(color, size, qty)
            if color and color not in colors:
                colors.append(color)
            if size and size not in sizes:
                sizes.append(size)
        self.ed_colors.setText(", ".join(colors))
        self.ed_sizes.setText(", ".join(sizes))

    def _add_variant_row(self, color: str, size: str, qty: int) -> None:
        row = self.tbl_variants.rowCount()
        self.tbl_variants.insertRow(row)
        self.tbl_variants.setItem(row, 0, QTableWidgetItem(color or ""))
        self.tbl_variants.setItem(row, 1, QTableWidgetItem(size or ""))

        spin = QSpinBox()
        spin.setRange(0, 1_000_000)
        spin.setValue(max(0, int(qty or 0)))
        spin.setFixedWidth(104)
        spin.setFixedHeight(30)
        spin.valueChanged.connect(lambda *_: self._sync_stock_total())
        self.tbl_variants.setCellWidget(row, 2, spin)
        self.tbl_variants.setRowHeight(row, 42)
        self._sync_stock_total()

    def _remove_selected_variant(self) -> None:
        row = self.tbl_variants.currentRow()
        if row >= 0:
            self.tbl_variants.removeRow(row)
            self._sync_stock_total()

    def _build_variants_from_inputs(self) -> None:
        colors = self._split_csv(self.ed_colors.text()) or [""]
        sizes = self._split_csv(self.ed_sizes.text()) or [""]
        existing = self._variant_qty_map()
        self.tbl_variants.setRowCount(0)
        for color in colors:
            for size in sizes:
                key = self._variant_key(color, size)
                self._add_variant_row(color, size, existing.get(key, 0))
        self._sync_stock_total()

    def _variant_qty_map(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in range(self.tbl_variants.rowCount()):
            color_item = self.tbl_variants.item(row, 0)
            size_item = self.tbl_variants.item(row, 1)
            color = color_item.text().strip() if color_item else ""
            size = size_item.text().strip() if size_item else ""
            key = self._variant_key(color, size)
            if not key:
                continue
            spin = self.tbl_variants.cellWidget(row, 2)
            qty = spin.value() if isinstance(spin, QSpinBox) else 0
            out[key] = max(0, int(qty))
        return out

    def _sync_grade_enabled(self, enabled: bool) -> None:
        self.ed_stock_qty.setReadOnly(enabled)
        self.ed_colors.setEnabled(enabled)
        self.ed_sizes.setEnabled(enabled)
        self.tbl_variants.setEnabled(enabled)
        self.grade_helper.setVisible(enabled)
        self.grade_builder_widget.setVisible(enabled)
        self.tbl_variants.setVisible(enabled)
        self.lbl_grade_total.setVisible(enabled)
        self.variants_card.setMinimumHeight(360 if enabled else 74)
        self.variants_card.setMaximumHeight(360 if enabled else 92)
        self.variants_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if enabled and self.tbl_variants.rowCount() == 0:
            self._build_variants_from_inputs()
        self._sync_stock_total()

    def _sync_stock_total(self) -> None:
        total = sum(self._variant_qty_map().values())
        if hasattr(self, "lbl_grade_total"):
            self.lbl_grade_total.setText(f"Total da grade: {total}")
        if hasattr(self, "ck_has_grade") and self.ck_has_grade.isChecked():
            self.ed_stock_qty.setText(str(total))

    def _choose_photo(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar foto do produto",
            "",
            "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if file_path:
            self.ed_photo_path.setText(file_path)

    def _refresh_photo_preview(self) -> None:
        path = self.ed_photo_path.text().strip() if hasattr(self, "ed_photo_path") else ""
        pixmap = QPixmap(path) if path else QPixmap()
        if not pixmap.isNull():
            self.photo_preview.setPixmap(
                pixmap.scaled(220, 130, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
            self.photo_preview.setText("")
            return
        self.photo_preview.setPixmap(QPixmap())
        self.photo_preview.setText("+")

    @staticmethod
    def _ean13_check_digit(base12: str) -> str:
        total = 0
        for idx, ch in enumerate(base12):
            n = int(ch)
            total += n if (idx % 2 == 0) else n * 3
        digit = (10 - (total % 10)) % 10
        return str(digit)

    def _generate_barcode(self) -> None:
        base12 = "".join(str(random.randint(0, 9)) for _ in range(12))
        self.ed_barcode.setText(base12 + self._ean13_check_digit(base12))

    @staticmethod
    def _to_float(text: str, default: float = 0.0) -> float:
        value = (text or "").strip().replace("R$", "").strip()
        if "," in value:
            value = value.replace(".", "").replace(",", ".")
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

    @classmethod
    def _parse_qty_map(cls, raw: str | None) -> dict[str, int]:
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
            qty = max(0, cls._to_int(value, 0))
            out[key] = qty
        return out

    @staticmethod
    def _serialize_qty_map(data: dict[str, int]) -> str | None:
        parts = [f"{key}={max(0, int(qty))}" for key, qty in data.items() if key]
        return ",".join(parts) if parts else None

    @staticmethod
    def _split_csv(text: str) -> list[str]:
        return [part.strip() for part in (text or "").split(",") if part.strip()]

    @staticmethod
    def _variant_key(color: str, size: str) -> str:
        color = (color or "").strip()
        size = (size or "").strip()
        if color and size:
            return f"{color} / {size}"
        return color or size

    @staticmethod
    def _split_variant_key(key: str) -> tuple[str, str]:
        text = (key or "").strip()
        if " / " in text:
            color, size = text.split(" / ", 1)
            return color.strip(), size.strip()
        if "|" in text:
            color, size = text.split("|", 1)
            return color.strip(), size.strip()
        return "", text

    def values(self) -> dict:
        has_grade = self.ck_has_grade.isChecked()
        grade_qty_map = self._variant_qty_map() if has_grade else {}
        stock_qty = self._to_int(self.ed_stock_qty.text(), 0)
        if has_grade:
            stock_qty = sum(grade_qty_map.values())

        return {
            "name": self.ed_name.text().strip(),
            "sku": self.ed_sku.text().strip() or None,
            "price": self._to_float(self.ed_price.text(), 0.0),
            "cost_price": self._to_float(self.ed_cost_price.text(), 0.0),
            "stock_qty": stock_qty,
            "min_stock": self._to_int(self.ed_min_stock.text(), 0),
            "ncm_code": self.ed_ncm.text().strip() or None,
            "category": self.ed_category.text().strip() or None,
            "brand": self.ed_brand.text().strip() or None,
            "collection": self.ed_collection.text().strip() or None,
            "attributes": self.ed_attributes.text().strip() or None,
            "grade": None,
            "color": None,
            "barcode": self.ed_barcode.text().strip() or None,
            "has_grade": has_grade,
            "size_qty_map": self._serialize_qty_map(grade_qty_map) if has_grade else None,
            "color_qty_map": None,
            "photo_path": self.ed_photo_path.text().strip() or None,
        }
