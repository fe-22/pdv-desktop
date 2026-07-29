from __future__ import annotations

import sqlite3
from datetime import datetime

from PySide6.QtCore import QMarginsF, QRect, QSizeF, Qt
from PySide6.QtGui import QFont, QImage, QPageLayout, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.auth import current_session
from app.core.config import settings
from app.core.qr_code import make_qr_matrix


DELIVERY_STATUSES = [
    "Aguardando separacao",
    "Separado",
    "Saiu para entrega",
    "Entregue",
    "Cancelado",
]
DELIVERY_LABEL_WIDTH_MM = 100
DELIVERY_LABEL_HEIGHT_MM = 150
DELIVERY_LABEL_MARGIN_MM = 5


def ensure_delivery_schema(db_path: str | None = None):
    path = db_path or settings.db_file_path
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS delivery_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL UNIQUE,
                sale_code TEXT,
                customer_id INTEGER,
                customer_name TEXT NOT NULL,
                customer_phone TEXT,
                delivery_address TEXT NOT NULL,
                delivery_reference TEXT,
                carrier TEXT,
                freight_value REAL NOT NULL DEFAULT 0,
                delivery_status TEXT NOT NULL DEFAULT 'Aguardando separacao',
                tracking_code TEXT,
                package_count INTEGER NOT NULL DEFAULT 1,
                notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )
        for column, definition in (
            ("sale_id", "INTEGER"),
            ("sale_code", "TEXT"),
            ("customer_id", "INTEGER"),
            ("customer_name", "TEXT NOT NULL DEFAULT 'Cliente'"),
            ("customer_phone", "TEXT"),
            ("delivery_address", "TEXT NOT NULL DEFAULT ''"),
            ("delivery_reference", "TEXT"),
            ("carrier", "TEXT"),
            ("freight_value", "REAL NOT NULL DEFAULT 0"),
            ("delivery_status", "TEXT NOT NULL DEFAULT 'Aguardando separacao'"),
            ("tracking_code", "TEXT"),
            ("package_count", "INTEGER NOT NULL DEFAULT 1"),
            ("notes", "TEXT"),
            ("created_at", "TEXT NOT NULL DEFAULT ''"),
            ("updated_at", "TEXT"),
        ):
            try:
                conn.execute(f"SELECT {column} FROM delivery_orders LIMIT 1")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE delivery_orders ADD COLUMN {column} {definition}")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_delivery_orders_status
            ON delivery_orders (delivery_status, created_at)
            """
        )
        conn.commit()
    finally:
        conn.close()


def delivery_code(delivery_id) -> str:
    try:
        numeric_id = int(delivery_id)
    except (TypeError, ValueError):
        numeric_id = 0
    return f"ENT-{numeric_id:06d}"


class DeliveryPage(QWidget):
    def __init__(self, bus=None):
        super().__init__()
        self.bus = bus
        self._db_path = settings.db_file_path
        ensure_delivery_schema(self._db_path)
        self.setObjectName("DeliveryPage")
        self.init_ui()
        self.connect_events()
        self.load_deliveries()

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(12)

        header = QFrame()
        header.setStyleSheet("QFrame { background:#0f766e; border-radius:10px; } QLabel { color:white; }")
        header_lay = QVBoxLayout(header)
        title = QLabel("Expedicao / Delivery")
        title.setStyleSheet("font-size:22px;font-weight:900;")
        subtitle = QLabel("Acompanhe entregas geradas no PDV e reimprima etiquetas.")
        subtitle.setStyleSheet("font-size:12px;")
        header_lay.addWidget(title)
        header_lay.addWidget(subtitle)
        root.addWidget(header)

        tools = QHBoxLayout()
        tools.addWidget(QLabel("Filtro:"))
        self.cmb_filter = QComboBox()
        self.cmb_filter.addItem("Todos", "")
        for status in DELIVERY_STATUSES:
            self.cmb_filter.addItem(status, status)
        self.cmb_filter.currentIndexChanged.connect(self.load_deliveries)
        tools.addWidget(self.cmb_filter)
        tools.addStretch(1)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_deliveries)
        tools.addWidget(btn_refresh)
        root.addLayout(tools)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Entrega", "Venda", "Cliente", "Telefone", "Transportador", "Frete", "Status", "Criado em"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnHidden(0, True)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeToContents)
        root.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.cmb_status = QComboBox()
        self.cmb_status.addItems(DELIVERY_STATUSES)
        btn_status = QPushButton("Atualizar status")
        btn_status.clicked.connect(self.update_selected_status)
        btn_label = QPushButton("Reimprimir etiqueta")
        btn_label.clicked.connect(self.print_selected_label)
        actions.addWidget(QLabel("Status:"))
        actions.addWidget(self.cmb_status)
        actions.addWidget(btn_status)
        actions.addStretch(1)
        actions.addWidget(btn_label)
        root.addLayout(actions)

    def connect_events(self):
        if not self.bus:
            return
        if hasattr(self.bus, "delivery_orders_changed"):
            self.bus.delivery_orders_changed.connect(self.load_deliveries)
        elif hasattr(self.bus, "subscribe"):
            self.bus.subscribe("delivery_orders_changed", lambda *_args, **_kwargs: self.load_deliveries())

    def showEvent(self, event):
        super().showEvent(event)
        self.load_deliveries()

    @staticmethod
    def _money(value) -> str:
        return f"R$ {float(value or 0.0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @staticmethod
    def _format_datetime(value) -> str:
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return str(value or "")

    def _selected_delivery_id(self) -> int | None:
        row = self.table.currentRow()
        if row < 0 or not self.table.item(row, 0):
            return None
        return int(self.table.item(row, 0).text())

    def load_deliveries(self, *_args):
        ensure_delivery_schema(self._db_path)
        selected_status = self.cmb_filter.currentData() if hasattr(self, "cmb_filter") else ""
        params = []
        where = ""
        if selected_status:
            where = "WHERE delivery_status = ?"
            params.append(selected_status)

        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                f"""
                SELECT *
                  FROM delivery_orders
                  {where}
                 ORDER BY datetime(COALESCE(updated_at, created_at)) DESC, id DESC
                """,
                params,
            ).fetchall()
        finally:
            conn.close()

        self.table.setRowCount(0)
        for item in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                item["id"],
                delivery_code(item["id"]),
                item["sale_code"] or f"VENDA-{item['sale_id']}",
                item["customer_name"],
                item["customer_phone"] or "",
                item["carrier"] or "",
                self._money(item["freight_value"]),
                item["delivery_status"],
                self._format_datetime(item["created_at"]),
            ]
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value or ""))
                if col in (1, 2, 6, 7, 8):
                    cell.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, cell)

    def _fetch_delivery(self, delivery_id: int) -> dict | None:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM delivery_orders WHERE id = ?", (int(delivery_id),)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def update_selected_status(self):
        delivery_id = self._selected_delivery_id()
        if delivery_id is None:
            QMessageBox.warning(self, "Expedicao", "Selecione uma entrega.")
            return
        status = self.cmb_status.currentText()
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute(
                "UPDATE delivery_orders SET delivery_status = ?, updated_at = ? WHERE id = ?",
                (status, datetime.now().isoformat(), int(delivery_id)),
            )
            conn.commit()
        finally:
            conn.close()
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit("delivery_orders_changed", {"action": "status_updated", "id": delivery_id})
        self.load_deliveries()

    @staticmethod
    def _qr_image(payload: str, module_px: int = 8, border_modules: int = 3) -> QImage | None:
        try:
            matrix = make_qr_matrix(payload)
        except Exception:
            return None
        module_count = len(matrix) + border_modules * 2
        image_size = module_count * module_px
        image = QImage(image_size, image_size, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        try:
            for y, row in enumerate(matrix):
                for x, dark in enumerate(row):
                    if dark:
                        painter.fillRect(
                            (x + border_modules) * module_px,
                            (y + border_modules) * module_px,
                            module_px,
                            module_px,
                            Qt.GlobalColor.black,
                        )
        finally:
            painter.end()
        return image

    @staticmethod
    def _safe_label(value, fallback="-") -> str:
        text = str(value or "").strip()
        return text if text else fallback

    def _delivery_qr_payload(self, data: dict) -> str:
        return (
            f"ENTREGA:{delivery_code(data.get('id'))}|"
            f"VENDA:{data.get('sale_id')}|"
            f"CLIENTE:{self._safe_label(data.get('customer_name'), '')}"
        )[:100]

    def _apply_label_page_setup(self, printer: QPrinter, doc_name: str):
        printer.setDocName(doc_name)
        page_size = QPageSize(
            QSizeF(DELIVERY_LABEL_WIDTH_MM, DELIVERY_LABEL_HEIGHT_MM),
            QPageSize.Millimeter,
            "Etiqueta Delivery 100x150mm",
        )
        printer.setPageSize(page_size)
        printer.setPageOrientation(QPageLayout.Portrait)
        printer.setFullPage(True)
        printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)

    def _draw_label_text(
        self,
        painter: QPainter,
        rect: QRect,
        text: str,
        *,
        size: int = 9,
        bold: bool = False,
        align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
    ):
        font = QFont("Segoe UI", size)
        font.setBold(bold)
        painter.setFont(font)
        painter.drawText(rect, int(align | Qt.TextFlag.TextWordWrap), text)

    def _render_label(self, printer: QPrinter, data: dict):
        painter = QPainter(printer)
        try:
            page_rect = printer.paperRect(QPrinter.Unit.DevicePixel)
            scale_x = page_rect.width() / DELIVERY_LABEL_WIDTH_MM
            scale_y = page_rect.height() / DELIVERY_LABEL_HEIGHT_MM

            def x(mm_value: float) -> int:
                return int(page_rect.left() + mm_value * scale_x)

            def y(mm_value: float) -> int:
                return int(page_rect.top() + mm_value * scale_y)

            def w(mm_value: float) -> int:
                return int(mm_value * scale_x)

            def h(mm_value: float) -> int:
                return int(mm_value * scale_y)

            def rect(left, top, width, height) -> QRect:
                return QRect(x(left), y(top), w(width), h(height))

            painter.fillRect(page_rect, Qt.GlobalColor.white)
            painter.setPen(QPen(Qt.GlobalColor.black, max(1, w(0.25))))
            painter.drawRect(rect(2, 2, DELIVERY_LABEL_WIDTH_MM - 4, DELIVERY_LABEL_HEIGHT_MM - 4))

            margin = DELIVERY_LABEL_MARGIN_MM
            content_w = DELIVERY_LABEL_WIDTH_MM - margin * 2

            self._draw_label_text(
                painter,
                rect(margin, 5, content_w, 9),
                "ETIQUETA DE DELIVERY",
                size=13,
                bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )

            company_name = str(getattr(current_session, "company_name", "") or "").strip() or "FTHEC ERP Enterprise"
            sender = company_name
            company_phone = str(getattr(current_session, "company_phone", "") or "").strip()
            if company_phone:
                sender += f"\nContato: {company_phone}"

            painter.drawRect(rect(margin, 17, content_w, 20))
            self._draw_label_text(painter, rect(margin + 2, 19, content_w - 4, 16), "REMETENTE\n" + sender, size=8)

            destination_lines = [
                self._safe_label(data.get("customer_name"), "Cliente nao informado"),
                self._safe_label(data.get("delivery_address"), "Endereco nao informado"),
            ]
            reference = self._safe_label(data.get("delivery_reference"), "")
            if reference:
                destination_lines.append(f"Referencia: {reference}")
            phone = self._safe_label(data.get("customer_phone"), "")
            if phone:
                destination_lines.append(f"Telefone: {phone}")

            painter.drawRect(rect(margin, 42, content_w, 52))
            self._draw_label_text(painter, rect(margin + 2, 44, content_w - 4, 7), "DESTINATARIO", size=8, bold=True)
            self._draw_label_text(painter, rect(margin + 2, 52, content_w - 4, 39), "\n".join(destination_lines), size=11, bold=True)

            tracking = self._safe_label(data.get("tracking_code"), delivery_code(data.get("id")))
            carrier = self._safe_label(data.get("carrier"), "Nao informado")
            notes = self._safe_label(data.get("notes"), "")
            label_info = (
                f"Entrega: {delivery_code(data.get('id'))}\n"
                f"Venda: {data.get('sale_code') or ('VENDA-' + str(data.get('sale_id')))}\n"
                f"Transportador: {carrier}\n"
                f"Frete: {self._money(data.get('freight_value'))}\n"
                f"Rastreio: {tracking}\n"
                f"Volumes: {int(data.get('package_count') or 1)}"
            )
            painter.drawRect(rect(margin, 99, 58, 34))
            self._draw_label_text(painter, rect(margin + 2, 101, 54, 30), label_info, size=8)

            qr_payload = self._delivery_qr_payload(data)
            qr_image = self._qr_image(qr_payload)
            if qr_image is not None and not qr_image.isNull():
                qr_rect = rect(69, 101, 25, 25)
                painter.drawImage(qr_rect, qr_image.scaled(qr_rect.size(), Qt.AspectRatioMode.KeepAspectRatio))
                self._draw_label_text(
                    painter,
                    rect(66, 128, 31, 6),
                    "QR ENTREGA",
                    size=7,
                    bold=True,
                    align=Qt.AlignmentFlag.AlignCenter,
                )

            if notes:
                painter.drawRect(rect(margin, 137, content_w, 8))
                self._draw_label_text(painter, rect(margin + 2, 138, content_w - 4, 6), f"Obs: {notes}", size=7)
        finally:
            painter.end()

    def print_selected_label(self):
        delivery_id = self._selected_delivery_id()
        if delivery_id is None:
            QMessageBox.warning(self, "Etiqueta delivery", "Selecione uma entrega.")
            return
        data = self._fetch_delivery(delivery_id)
        if not data:
            QMessageBox.warning(self, "Etiqueta delivery", "Entrega nao encontrada.")
            return
        self.print_label(data)

    def print_label(self, data: dict):
        if not QPrinterInfo.availablePrinters():
            QMessageBox.warning(self, "Etiqueta delivery", "Nenhuma impressora instalada foi encontrada.")
            return
        printer = QPrinter(QPrinter.HighResolution)
        self._apply_label_page_setup(printer, f"etiqueta_delivery_{delivery_code(data.get('id'))}")
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle(f"Etiqueta delivery - {delivery_code(data.get('id'))}")
        preview.resize(900, 700)
        preview.paintRequested.connect(lambda target_printer: self._render_label(target_printer, data))
        preview.exec()
