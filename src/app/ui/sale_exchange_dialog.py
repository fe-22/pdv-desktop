from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
)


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
            out[key] = max(0, int(float(value.strip().replace(",", "."))))
        except Exception:
            out[key] = 0
    return out


class SaleExchangeDialog(QDialog):
    def __init__(
        self,
        parent=None,
        sales: list[dict] | None = None,
        products: list[dict] | None = None,
        initial_sale_id: int | None = None,
        initial_item_id: int | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Troca de Mercadoria")
        self.setMinimumWidth(620)
        self.setStyleSheet("""
            QDialog, QWidget { background-color: #ffffff; color: #111827; }
            QLabel { color: #111827; background: transparent; }
            QComboBox, QLineEdit, QSpinBox {
                background-color: #ffffff;
                color: #111827;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 6px;
            }
            QComboBox QAbstractItemView {
                background-color: #ffffff;
                color: #111827;
                selection-background-color: #dbeafe;
                selection-color: #0f172a;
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
        """)
        self.sales = sales or []
        self.products = products or []
        self._products_by_id = {
            int(p["id"]): p for p in self.products if p.get("id") is not None
        }

        layout = QFormLayout(self)

        self.cmb_sale = QComboBox()
        self.cmb_sale.currentIndexChanged.connect(self._populate_items)
        layout.addRow("Venda:", self.cmb_sale)

        self.cmb_item = QComboBox()
        self.cmb_item.currentIndexChanged.connect(self._sync_qty_from_item)
        layout.addRow("Item vendido:", self.cmb_item)

        self.cmb_product = QComboBox()
        self.cmb_product.currentIndexChanged.connect(self._populate_grade_options)
        layout.addRow("Novo produto:", self.cmb_product)

        self.sp_qty = QSpinBox()
        self.sp_qty.setRange(1, 9999)
        layout.addRow("Quantidade:", self.sp_qty)

        self.cmb_size = QComboBox()
        layout.addRow("Tamanho:", self.cmb_size)

        self.cmb_color = QComboBox()
        layout.addRow("Cor:", self.cmb_color)

        self.ed_reason = QLineEdit("Troca de mercadoria")
        layout.addRow("Motivo:", self.ed_reason)

        self.lbl_difference = QLabel("Diferença: R$ 0,00")
        layout.addRow("", self.lbl_difference)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        self._populate_sales(initial_sale_id)
        self._populate_products()
        self._select_item(initial_item_id)
        self._populate_grade_options()
        self._update_difference()
        self.cmb_item.currentIndexChanged.connect(self._update_difference)
        self.cmb_product.currentIndexChanged.connect(self._update_difference)
        self.sp_qty.valueChanged.connect(self._update_difference)

    def _populate_sales(self, initial_sale_id: int | None):
        self.cmb_sale.clear()
        for sale in self.sales:
            sale_id = int(sale.get("id", 0) or 0)
            created = str(sale.get("created_at") or "")[:19]
            total = float(sale.get("total", 0.0) or 0.0)
            label = f"#{sale_id} - {created} - R$ {total:,.2f}"
            self.cmb_sale.addItem(label, sale_id)
        if initial_sale_id is not None:
            idx = self.cmb_sale.findData(int(initial_sale_id))
            if idx >= 0:
                self.cmb_sale.setCurrentIndex(idx)
        self._populate_items()

    def _populate_items(self):
        self.cmb_item.blockSignals(True)
        self.cmb_item.clear()
        sale = self.current_sale()
        for item in sale.get("items", []) if sale else []:
            item_id = int(item.get("id", 0) or 0)
            qty = int(item.get("qty", 0) or 0)
            product_name = item.get("product_name") or f"Produto #{item.get('product_id')}"
            grade = self._grade_label(item)
            unit_price = float(item.get("unit_price", 0.0) or 0.0)
            label = f"Item #{item_id} - {qty}x {product_name}{grade} - R$ {unit_price:,.2f}"
            self.cmb_item.addItem(label, item_id)
        self.cmb_item.blockSignals(False)
        self._sync_qty_from_item()

    def _populate_products(self):
        self.cmb_product.clear()
        for product in self.products:
            product_id = int(product.get("id", 0) or 0)
            name = product.get("name") or f"Produto #{product_id}"
            stock = int(product.get("stock_qty", 0) or 0)
            price = float(product.get("price", 0.0) or 0.0)
            self.cmb_product.addItem(f"{name} - estoque {stock} - R$ {price:,.2f}", product_id)

    def _populate_grade_options(self):
        product = self.current_product()
        self.cmb_size.clear()
        self.cmb_color.clear()
        self.cmb_size.addItem("Sem tamanho", "")
        self.cmb_color.addItem("Sem cor", "")
        if not product:
            return

        size_map = _parse_qty_map(product.get("size_qty_map"))
        color_map = _parse_qty_map(product.get("color_qty_map"))
        for size, qty in size_map.items():
            if qty > 0:
                self.cmb_size.addItem(f"{size} ({qty})", size)
        for color, qty in color_map.items():
            if qty > 0:
                self.cmb_color.addItem(f"{color} ({qty})", color)

        if bool(product.get("has_grade")):
            if self.cmb_size.count() > 1:
                self.cmb_size.setCurrentIndex(1)
            if self.cmb_color.count() > 1:
                self.cmb_color.setCurrentIndex(1)

    def _select_item(self, initial_item_id: int | None):
        if initial_item_id is None:
            return
        idx = self.cmb_item.findData(int(initial_item_id))
        if idx >= 0:
            self.cmb_item.setCurrentIndex(idx)

    def _sync_qty_from_item(self):
        item = self.current_item()
        qty = int(item.get("qty", 1) or 1) if item else 1
        self.sp_qty.setValue(max(1, qty))
        self._update_difference()

    def _update_difference(self):
        item = self.current_item()
        product = self.current_product()
        old_total = 0.0
        if item:
            old_total = float(item.get("unit_price", 0.0) or 0.0) * int(item.get("qty", 0) or 0)
        new_total = 0.0
        if product:
            new_total = float(product.get("price", 0.0) or 0.0) * int(self.sp_qty.value())
        diff = new_total - old_total
        self.lbl_difference.setText(f"Diferença: R$ {diff:,.2f}")

    @staticmethod
    def _grade_label(item: dict) -> str:
        size = item.get("size") or ""
        color = item.get("color") or ""
        if size or color:
            return f" [{size or '-'} / {color or '-'}]"
        return ""

    def current_sale(self) -> dict | None:
        sale_id = self.cmb_sale.currentData()
        for sale in self.sales:
            if int(sale.get("id", 0) or 0) == int(sale_id or 0):
                return sale
        return None

    def current_item(self) -> dict | None:
        sale = self.current_sale()
        item_id = self.cmb_item.currentData()
        for item in sale.get("items", []) if sale else []:
            if int(item.get("id", 0) or 0) == int(item_id or 0):
                return item
        return None

    def current_product(self) -> dict | None:
        product_id = self.cmb_product.currentData()
        if product_id is None:
            return None
        return self._products_by_id.get(int(product_id))

    def values(self) -> dict:
        return {
            "sale_id": int(self.cmb_sale.currentData()),
            "sale_item_id": int(self.cmb_item.currentData()),
            "new_product_id": int(self.cmb_product.currentData()),
            "qty": int(self.sp_qty.value()),
            "size": self.cmb_size.currentData() or None,
            "color": self.cmb_color.currentData() or None,
            "reason": self.ed_reason.text().strip() or "Troca de mercadoria",
        }
