from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
from PySide6.QtCore import QDate, Qt, QTime, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from app.clients.api_client import ApiClient


STATUSES = ["Agendado", "Confirmado", "Em atendimento", "Finalizado", "Cancelado", "Faltou"]
STATUS_COLORS = {
    "Agendado": "#dbeafe",
    "Confirmado": "#dcfce7",
    "Em atendimento": "#fef3c7",
    "Finalizado": "#e5e7eb",
    "Cancelado": "#fee2e2",
    "Faltou": "#ffedd5",
}
ACTIVE_APPOINTMENT_STATUSES = set(STATUSES) - {"Cancelado", "Faltou"}


def _money(value) -> str:
    try:
        return f"R$ {float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return "R$ 0,00"


def _format_dt(value: str) -> str:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%H:%M")
    except Exception:
        return str(value or "")


def _format_date(value: str) -> str:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except Exception:
        return str(value or "")[:10]


def _parse_dt(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=None)
    except Exception:
        return None


def _error_message(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            detail = exc.response.json().get("detail")
            if detail:
                return str(detail)
        except Exception:
            pass
    return str(exc)


def _is_api_unavailable(exc: Exception) -> bool:
    return isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.PoolTimeout,
        ),
    )


class BeautySalonPage(QWidget):
    def __init__(self, api_base_url: str, bus=None):
        super().__init__()
        self.client = ApiClient(api_base_url)
        self.bus = bus
        self.professionals: list[dict] = []
        self.services: list[dict] = []
        self.current_appointments: list[dict] = []
        self.current_payments: list[dict] = []
        self.financial_cards: dict[str, dict[str, QLabel]] = {}
        self._payments_api_warning_shown = False
        self._marked_busy_dates: set[str] = set()
        self._calendar_busy_format = QTextCharFormat()
        self._calendar_busy_format.setBackground(QBrush(QColor("#fde68a")))
        self._calendar_busy_format.setForeground(QBrush(QColor("#7c2d12")))
        self._calendar_busy_format.setFontWeight(700)
        self.setWindowTitle("Salão de Beleza - FTHEC ERP Enterprise")
        self.init_ui()
        self._connect_bus_events()
        self.reload_all()

    def _connect_bus_events(self):
        if not self.bus:
            return
        if hasattr(self.bus, "beauty_appointments_changed"):
            self.bus.beauty_appointments_changed.connect(self._on_beauty_appointments_changed)
        elif hasattr(self.bus, "subscribe"):
            self.bus.subscribe("beauty_appointments_changed", self._on_beauty_appointments_changed)
        if hasattr(self.bus, "beauty_payments_changed"):
            self.bus.beauty_payments_changed.connect(self._on_beauty_payments_changed)
        elif hasattr(self.bus, "subscribe"):
            self.bus.subscribe("beauty_payments_changed", self._on_beauty_payments_changed)
        if hasattr(self.bus, "beauty_catalog_changed"):
            self.bus.beauty_catalog_changed.connect(self._on_beauty_catalog_changed)
        elif hasattr(self.bus, "subscribe"):
            self.bus.subscribe("beauty_catalog_changed", self._on_beauty_catalog_changed)

    def _emit_bus_event(self, event_name: str, payload: dict | None = None):
        if self.bus and hasattr(self.bus, "emit"):
            self.bus.emit(event_name, payload or {})

    def _on_beauty_appointments_changed(self, _payload=None):
        self.refresh_calendar_busy_days()
        self.load_appointments()
        self.refresh_financial_summary()

    def _on_beauty_payments_changed(self, _payload=None):
        self.load_payments()
        self.refresh_financial_summary()

    def _on_beauty_catalog_changed(self, _payload=None):
        self.load_professionals()
        self.load_services()
        self.load_appointments()
        self.refresh_calendar_busy_days()
        self.refresh_financial_summary()

    def showEvent(self, event):
        super().showEvent(event)
        self.reload_all()

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        header = QFrame()
        header.setStyleSheet(
            "QFrame { background-color: #0f766e; border-radius: 12px; }"
            "QLabel { color: white; background: transparent; }"
        )
        header_lay = QVBoxLayout(header)
        header_lay.setContentsMargins(20, 16, 20, 16)
        title = QLabel("Módulo Salão de Beleza")
        title.setStyleSheet("font-size: 24px; font-weight: 800;")
        subtitle = QLabel("Agenda, profissionais e serviços para cabeleireiros, barbearias e estética.")
        subtitle.setStyleSheet("font-size: 13px;")
        header_lay.addWidget(title)
        header_lay.addWidget(subtitle)
        root.addWidget(header)

        self._setup_financial_summary(root)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self.tab_agenda = QWidget()
        self.tab_professionals = QWidget()
        self.tab_services = QWidget()
        self.tab_payments = QWidget()
        self.tabs.addTab(self.tab_agenda, "Agenda")
        self.tabs.addTab(self.tab_professionals, "Profissionais")
        self.tabs.addTab(self.tab_services, "Serviços")
        self.tabs.addTab(self.tab_payments, "Pagamentos")

        self._setup_agenda_tab()
        self._setup_professionals_tab()
        self._setup_services_tab()
        self._setup_payments_tab()

    def _setup_financial_summary(self, root: QVBoxLayout):
        row = QHBoxLayout()
        row.setSpacing(12)
        for key, title in (("daily", "Diário"), ("weekly", "Semanal"), ("monthly", "Mensal")):
            card = QFrame()
            card.setStyleSheet(
                """
                QFrame {
                    background-color: #111827;
                    border: 1px solid #334155;
                    border-radius: 10px;
                }
                QLabel {
                    background: transparent;
                    color: #e5e7eb;
                }
                """
            )
            layout = QVBoxLayout(card)
            layout.setContentsMargins(14, 10, 14, 10)
            lbl_title = QLabel(title)
            lbl_title.setStyleSheet("font-size:13px;font-weight:800;color:#f8fafc;")
            lbl_gross = QLabel("Faturamento: R$ 0,00")
            lbl_paid = QLabel("Pagamentos: R$ 0,00")
            lbl_net = QLabel("Líquido: R$ 0,00")
            lbl_net.setStyleSheet("font-size:16px;font-weight:900;color:#86efac;")
            layout.addWidget(lbl_title)
            layout.addWidget(lbl_gross)
            layout.addWidget(lbl_paid)
            layout.addWidget(lbl_net)
            row.addWidget(card)
            self.financial_cards[key] = {
                "gross": lbl_gross,
                "payments": lbl_paid,
                "net": lbl_net,
            }
        root.addLayout(row)

    def _setup_agenda_tab(self):
        layout = QHBoxLayout(self.tab_agenda)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(16)

        left_scroll = QScrollArea()
        left_scroll.setObjectName("agendaLeftacroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setMinimumWidth(430)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setStyleSheet(
            """
            QScrollArea#agendaLeftacroll {
                border: none;
                background: transparent;
            }
            QScrollArea#agendaLeftacroll > QWidget {
                background: transparent;
            }
            """
        )
        left_container = QWidget()
        left_container.setObjectName("agendaLeftPanel")
        left_container.setStyleSheet("QWidget#agendaLeftPanel { background: transparent; }")
        left = QVBoxLayout(left_container)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setSelectedDate(QDate.currentDate())
        self.calendar.selectionChanged.connect(self.load_appointments)
        self.calendar.currentPageChanged.connect(self.refresh_calendar_busy_days)
        left.addWidget(self.calendar)

        form = QGroupBox("Novo agendamento")
        grid = QGridLayout(form)
        grid.setContentsMargins(10, 14, 10, 10)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.inp_client_name = QLineEdit()
        self.inp_client_name.setPlaceholderText("Nome do cliente")
        self.inp_client_phone = QLineEdit()
        self.inp_client_phone.setPlaceholderText("WhatsApp")
        self.inp_client_doc = QLineEdit()
        self.inp_client_doc.setPlaceholderText("CPF opcional")
        self.cmb_professional = QComboBox()
        self.cmb_service = QComboBox()
        self.inp_start_time = QTimeEdit(QTime.currentTime())
        self.inp_start_time.setDisplayFormat("HH:mm")
        self.cmb_new_status = QComboBox()
        self.cmb_new_status.addItems(STATUSES)
        self.inp_notes = QTextEdit()
        self.inp_notes.setPlaceholderText("Observações, preferências, fórmula de cor, produtos usados...")
        self.inp_notes.setFixedHeight(42)
        self.lbl_busy_slots = QLabel("Horários ocupados: nenhum")
        self.lbl_busy_slots.setWordWrap(True)
        self.lbl_busy_slots.setStyleSheet("color:#fbbf24;font-size:12px;")
        self.lbl_time_availability = QLabel("Selecione data, profissional e serviço para validar o horário.")
        self.lbl_time_availability.setWordWrap(True)
        self.lbl_time_availability.setStyleSheet("color:#94a3b8;font-size:12px;")

        grid.addWidget(QLabel("Cliente:"), 0, 0)
        grid.addWidget(self.inp_client_name, 0, 1, 1, 3)
        grid.addWidget(QLabel("WhatsApp:"), 1, 0)
        grid.addWidget(self.inp_client_phone, 1, 1)
        grid.addWidget(QLabel("CPF:"), 1, 2)
        grid.addWidget(self.inp_client_doc, 1, 3)
        grid.addWidget(QLabel("Profissional:"), 2, 0)
        grid.addWidget(self.cmb_professional, 2, 1)
        grid.addWidget(QLabel("Serviço:"), 2, 2)
        grid.addWidget(self.cmb_service, 2, 3)
        grid.addWidget(QLabel("Início:"), 3, 0)
        grid.addWidget(self.inp_start_time, 3, 1)
        grid.addWidget(QLabel("Status:"), 3, 2)
        grid.addWidget(self.cmb_new_status, 3, 3)
        grid.addWidget(QLabel("Obs.:"), 4, 0)
        grid.addWidget(self.inp_notes, 4, 1, 1, 3)
        grid.addWidget(self.lbl_busy_slots, 5, 0, 1, 4)
        grid.addWidget(self.lbl_time_availability, 6, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        btn_create = QPushButton("Agendar")
        btn_create.clicked.connect(self.create_appointment)
        btn_create.setStyleSheet("background-color:#15803d;color:white;font-weight:700;padding:8px;border-radius:6px;")
        grid.addWidget(btn_create, 7, 0, 1, 4)
        left.addWidget(form)
        left.addStretch()
        left_scroll.setWidget(left_container)
        layout.addWidget(left_scroll, 1)

        right = QVBoxLayout()
        self.lbl_agenda_date = QLabel()
        self.lbl_agenda_date.setStyleSheet("font-size: 20px; font-weight: 800; color: #f8fafc;")
        right.addWidget(self.lbl_agenda_date)

        self.table_appointments = QTableWidget(0, 9)
        self.table_appointments.setStyleSheet(
            """
            QTableWidget {
                background-color: #161b22;
                color: #111827;
                gridline-color: #334155;
                border: 1px solid #334155;
                selection-background-color: #bfdbfe;
                selection-color: #0f172a;
            }
            QTableWidget::item {
                color: #111827;
                padding: 4px 6px;
            }
            QTableWidget::item:selected {
                background-color: #bfdbfe;
                color: #0f172a;
            }
            QHeaderView::section {
                background-color: #1b2230;
                color: #f8fafc;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid #334155;
            }
            """
        )
        self.table_appointments.setHorizontalHeaderLabels(
            ["Hora", "Cliente", "Profissional", "Serviço", "Status", "Valor", "Contato", "Obs.", "ID"]
        )
        self.table_appointments.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_appointments.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_appointments.setAlternatingRowColors(True)
        self.table_appointments.verticalHeader().setVisible(False)
        self.table_appointments.setColumnHidden(8, True)
        self.table_appointments.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table_appointments.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_appointments.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table_appointments.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table_appointments.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        right.addWidget(self.table_appointments, 1)

        actions = QHBoxLayout()
        self.cmb_status_update = QComboBox()
        self.cmb_status_update.addItems(STATUSES)
        btn_status = QPushButton("Atualizar status")
        btn_status.clicked.connect(self.update_selected_status)
        btn_whatsapp = QPushButton("WhatsApp")
        btn_whatsapp.clicked.connect(self.open_selected_whatsapp)
        btn_delete = QPushButton("Excluir")
        btn_delete.clicked.connect(self.delete_selected_appointment)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_appointments)
        actions.addWidget(QLabel("Status selecionado:"))
        actions.addWidget(self.cmb_status_update)
        actions.addWidget(btn_status)
        actions.addStretch()
        actions.addWidget(btn_whatsapp)
        actions.addWidget(btn_delete)
        actions.addWidget(btn_refresh)
        right.addLayout(actions)
        layout.addLayout(right, 2)

        self.inp_start_time.timeChanged.connect(self.update_time_availability)
        self.cmb_professional.currentIndexChanged.connect(self.update_time_availability)
        self.cmb_service.currentIndexChanged.connect(self.update_time_availability)

    def _setup_professionals_tab(self):
        layout = QVBoxLayout(self.tab_professionals)
        layout.setContentsMargins(10, 10, 10, 10)
        form = QGroupBox("Cadastro de profissional")
        grid = QGridLayout(form)
        self.prof_id = None
        self.inp_prof_name = QLineEdit()
        self.inp_prof_specialty = QLineEdit()
        self.inp_prof_phone = QLineEdit()
        self.inp_prof_days = QLineEdit()
        self.inp_prof_days.setPlaceholderText("Ex.: seg-sab")
        self.inp_prof_hours = QLineEdit()
        self.inp_prof_hours.setPlaceholderText("Ex.: 08:00-18:00")
        self.inp_prof_commission = QDoubleSpinBox()
        self.inp_prof_commission.setSuffix(" %")
        self.inp_prof_commission.setMaximum(100)
        self.inp_prof_goal = QDoubleSpinBox()
        self.inp_prof_goal.setPrefix("R$ ")
        self.inp_prof_goal.setMaximum(9999999)
        self.chk_prof_active = QCheckBox("Ativo")
        self.chk_prof_active.setChecked(True)

        fields = [
            ("Nome:", self.inp_prof_name),
            ("Especialidade:", self.inp_prof_specialty),
            ("Telefone:", self.inp_prof_phone),
            ("Dias:", self.inp_prof_days),
            ("Horários:", self.inp_prof_hours),
            ("Comissão:", self.inp_prof_commission),
            ("Meta:", self.inp_prof_goal),
            ("Status:", self.chk_prof_active),
        ]
        for idx, (label, widget) in enumerate(fields):
            grid.addWidget(QLabel(label), idx // 2, (idx % 2) * 2)
            grid.addWidget(widget, idx // 2, (idx % 2) * 2 + 1)

        btns = QHBoxLayout()
        btn_save = QPushButton("Salvar profissional")
        btn_save.clicked.connect(self.save_professional)
        btn_clear = QPushButton("Limpar")
        btn_clear.clicked.connect(self.clear_professional_form)
        btn_delete = QPushButton("Excluir selecionado")
        btn_delete.clicked.connect(self.delete_selected_professional)
        btns.addWidget(btn_save)
        btns.addWidget(btn_clear)
        btns.addStretch()
        btns.addWidget(btn_delete)
        grid.addLayout(btns, 4, 0, 1, 4)
        layout.addWidget(form)

        self.table_professionals = QTableWidget(0, 8)
        self.table_professionals.setHorizontalHeaderLabels(
            ["ID", "Nome", "Especialidade", "Telefone", "Comissão", "Dias", "Horários", "Meta"]
        )
        self.table_professionals.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_professionals.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_professionals.setAlternatingRowColors(True)
        self.table_professionals.verticalHeader().setVisible(False)
        self.table_professionals.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_professionals.cellDoubleClicked.connect(self.load_professional_into_form)
        layout.addWidget(self.table_professionals, 1)

    def _setup_services_tab(self):
        layout = QVBoxLayout(self.tab_services)
        layout.setContentsMargins(10, 10, 10, 10)
        form = QGroupBox("Cadastro de serviço")
        grid = QGridLayout(form)
        self.service_id = None
        self.inp_service_description = QLineEdit()
        self.inp_service_duration = QSpinBox()
        self.inp_service_duration.setRange(1, 1440)
        self.inp_service_duration.setValue(60)
        self.inp_service_duration.setSuffix(" min")
        self.inp_service_price = QDoubleSpinBox()
        self.inp_service_price.setPrefix("R$ ")
        self.inp_service_price.setMaximum(999999)
        self.inp_service_commission = QDoubleSpinBox()
        self.inp_service_commission.setSuffix(" %")
        self.inp_service_commission.setMaximum(100)
        self.chk_service_active = QCheckBox("Ativo")
        self.chk_service_active.setChecked(True)

        grid.addWidget(QLabel("Descrição:"), 0, 0)
        grid.addWidget(self.inp_service_description, 0, 1)
        grid.addWidget(QLabel("Duração:"), 0, 2)
        grid.addWidget(self.inp_service_duration, 0, 3)
        grid.addWidget(QLabel("Valor:"), 1, 0)
        grid.addWidget(self.inp_service_price, 1, 1)
        grid.addWidget(QLabel("Comissão:"), 1, 2)
        grid.addWidget(self.inp_service_commission, 1, 3)
        grid.addWidget(QLabel("Status:"), 2, 0)
        grid.addWidget(self.chk_service_active, 2, 1)

        btns = QHBoxLayout()
        btn_save = QPushButton("Salvar serviço")
        btn_save.clicked.connect(self.save_service)
        btn_clear = QPushButton("Limpar")
        btn_clear.clicked.connect(self.clear_service_form)
        btn_delete = QPushButton("Excluir selecionado")
        btn_delete.clicked.connect(self.delete_selected_service)
        btns.addWidget(btn_save)
        btns.addWidget(btn_clear)
        btns.addStretch()
        btns.addWidget(btn_delete)
        grid.addLayout(btns, 3, 0, 1, 4)
        layout.addWidget(form)

        self.table_services = QTableWidget(0, 5)
        self.table_services.setHorizontalHeaderLabels(["ID", "Descrição", "Duração", "Valor", "Comissão"])
        self.table_services.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_services.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_services.setAlternatingRowColors(True)
        self.table_services.verticalHeader().setVisible(False)
        self.table_services.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_services.cellDoubleClicked.connect(self.load_service_into_form)
        layout.addWidget(self.table_services, 1)

    def _setup_payments_tab(self):
        layout = QVBoxLayout(self.tab_payments)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        form = QGroupBox("Lançar pagamento")
        grid = QGridLayout(form)
        self.inp_payment_description = QLineEdit()
        self.inp_payment_description.setPlaceholderText("Ex.: comissão, fornecedor, aluguel, produto")
        self.cmb_payment_category = QComboBox()
        self.cmb_payment_category.addItems(["Profissional", "Comissão", "Produto", "Fornecedor", "Aluguel", "Conta", "Outros"])
        self.inp_payment_amount = QDoubleSpinBox()
        self.inp_payment_amount.setPrefix("R$ ")
        self.inp_payment_amount.setMaximum(9999999)
        self.inp_payment_amount.setDecimals(2)
        self.inp_payment_date = QDateEdit(QDate.currentDate())
        self.inp_payment_date.setCalendarPopup(True)
        self.inp_payment_date.setDisplayFormat("dd/MM/yyyy")
        self.inp_payment_notes = QTextEdit()
        self.inp_payment_notes.setPlaceholderText("Observações do pagamento...")
        self.inp_payment_notes.setFixedHeight(60)

        grid.addWidget(QLabel("Descrição:"), 0, 0)
        grid.addWidget(self.inp_payment_description, 0, 1)
        grid.addWidget(QLabel("Categoria:"), 0, 2)
        grid.addWidget(self.cmb_payment_category, 0, 3)
        grid.addWidget(QLabel("Valor:"), 1, 0)
        grid.addWidget(self.inp_payment_amount, 1, 1)
        grid.addWidget(QLabel("Data:"), 1, 2)
        grid.addWidget(self.inp_payment_date, 1, 3)
        grid.addWidget(QLabel("Obs.:"), 2, 0)
        grid.addWidget(self.inp_payment_notes, 2, 1, 1, 3)

        btns = QHBoxLayout()
        btn_save = QPushButton("Registrar pagamento")
        btn_save.clicked.connect(self.create_payment)
        btn_refresh = QPushButton("Atualizar")
        btn_refresh.clicked.connect(self.load_payments)
        btn_delete = QPushButton("Excluir selecionado")
        btn_delete.clicked.connect(self.delete_selected_payment)
        btns.addWidget(btn_save)
        btns.addWidget(btn_refresh)
        btns.addStretch()
        btns.addWidget(btn_delete)
        grid.addLayout(btns, 3, 0, 1, 4)
        layout.addWidget(form)

        self.table_payments = QTableWidget(0, 6)
        self.table_payments.setHorizontalHeaderLabels(["Data", "Descrição", "Categoria", "Valor", "Obs.", "ID"])
        self.table_payments.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_payments.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_payments.setAlternatingRowColors(True)
        self.table_payments.verticalHeader().setVisible(False)
        self.table_payments.setColumnHidden(5, True)
        self.table_payments.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_payments.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table_payments.setStyleSheet(
            """
            QTableWidget {
                background-color: #161b22;
                color: #e5e7eb;
                gridline-color: #334155;
                border: 1px solid #334155;
                selection-background-color: #334155;
                selection-color: #ffffff;
            }
            QTableWidget::item {
                color: #e5e7eb;
                padding: 4px 6px;
            }
            QHeaderView::section {
                background-color: #1b2230;
                color: #f8fafc;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid #334155;
            }
            """
        )
        layout.addWidget(self.table_payments, 1)

    def reload_all(self):
        self.load_professionals()
        self.load_services()
        self.refresh_calendar_busy_days()
        self.load_appointments()
        self.load_payments()
        self.refresh_financial_summary()

    def _selected_date(self) -> str:
        return self.calendar.selectedDate().toString("yyyy-MM-dd")

    def _selected_month_bounds(self) -> tuple[QDate, QDate]:
        selected = self.calendar.selectedDate()
        start = QDate(selected.year(), selected.month(), 1)
        return start, start.addMonths(1).addDays(-1)

    def _financial_periods(self) -> dict[str, tuple[QDate, QDate]]:
        selected = self.calendar.selectedDate()
        week_start = selected.addDays(1 - selected.dayOfWeek())
        month_start, month_end = self._selected_month_bounds()
        return {
            "daily": (selected, selected),
            "weekly": (week_start, week_start.addDays(6)),
            "monthly": (month_start, month_end),
        }

    @staticmethod
    def _date_key(value) -> str:
        parsed = _parse_dt(value)
        if parsed:
            return parsed.strftime("%Y-%m-%d")
        return str(value or "")[:10]

    @staticmethod
    def _in_date_range(date_key: str, start: QDate, end: QDate) -> bool:
        start_key = start.toString("yyyy-MM-dd")
        end_key = end.toString("yyyy-MM-dd")
        return bool(date_key) and start_key <= date_key <= end_key

    @staticmethod
    def _range_fetch_bounds(periods: dict[str, tuple[QDate, QDate]]) -> tuple[QDate, QDate]:
        starts = [period[0] for period in periods.values()]
        ends = [period[1] for period in periods.values()]
        return min(starts, key=lambda d: d.toJulianDay()), max(ends, key=lambda d: d.toJulianDay())

    def _sum_revenue(self, rows: list[dict], start: QDate, end: QDate) -> float:
        total = 0.0
        for item in rows:
            if str(item.get("status") or "") != "Finalizado":
                continue
            if self._in_date_range(self._date_key(item.get("start_at")), start, end):
                total += float(item.get("service_price") or 0)
        return total

    def _sum_payments(self, rows: list[dict], start: QDate, end: QDate) -> float:
        total = 0.0
        for item in rows:
            if self._in_date_range(self._date_key(item.get("paid_at")), start, end):
                total += float(item.get("amount") or 0)
        return total

    def _set_financial_card(self, key: str, gross: float, payments: float):
        card = self.financial_cards.get(key)
        if not card:
            return
        net = gross - payments
        card["gross"].setText(f"Faturamento: {_money(gross)}")
        card["payments"].setText(f"Pagamentos: {_money(payments)}")
        card["net"].setText(f"Líquido: {_money(net)}")
        color = "#86efac" if net >= 0 else "#fca5a5"
        card["net"].setStyleSheet(f"font-size:16px;font-weight:900;color:{color};")

    def refresh_financial_summary(self):
        if not self.financial_cards or not hasattr(self, "calendar"):
            return
        periods = self._financial_periods()
        fetch_start, fetch_end = self._range_fetch_bounds(periods)
        try:
            appointments = self.client.list_beauty_appointments_range(
                fetch_start.toString("yyyy-MM-dd"),
                fetch_end.toString("yyyy-MM-dd"),
            )
            payments = self.client.list_beauty_payments(
                fetch_start.toString("yyyy-MM-dd"),
                fetch_end.toString("yyyy-MM-dd"),
            )
        except Exception:
            return

        for key, (start, end) in periods.items():
            gross = self._sum_revenue(appointments, start, end)
            paid = self._sum_payments(payments, start, end)
            self._set_financial_card(key, gross, paid)

    def _current_id(self, table: QTableWidget, hidden_col: int = 0) -> int | None:
        row = table.currentRow()
        if row < 0 or not table.item(row, hidden_col):
            return None
        return int(table.item(row, hidden_col).text())

    def _is_active_appointment(self, item: dict) -> bool:
        return str(item.get("status") or "") in ACTIVE_APPOINTMENT_STATUSES

    def _selected_service_duration(self) -> int:
        service_id = self.cmb_service.currentData()
        if service_id is None:
            return 60
        for item in self.services:
            if int(item.get("id") or 0) == int(service_id):
                return max(int(item.get("duration_minutes") or 60), 1)
        return 60

    def _selected_start_end(self) -> tuple[datetime, datetime]:
        date_str = self._selected_date()
        time_str = self.inp_start_time.time().toString("HH:mm")
        start_at = datetime.fromisoformat(f"{date_str}T{time_str}:00")
        return start_at, start_at + timedelta(minutes=self._selected_service_duration())

    def _appointment_slot_label(self, item: dict, include_professional: bool = True) -> str:
        slot = f"{_format_dt(item.get('start_at'))}-{_format_dt(item.get('end_at'))}"
        if include_professional:
            professional = item.get("professional_name") or "Profissional"
            return f"{slot} ({professional})"
        return slot

    def _current_time_conflict(self) -> dict | None:
        professional_id = self.cmb_professional.currentData()
        if professional_id is None:
            return None

        start_at, end_at = self._selected_start_end()
        for item in self.current_appointments:
            if not self._is_active_appointment(item):
                continue
            if int(item.get("professional_id") or 0) != int(professional_id):
                continue
            item_start = _parse_dt(item.get("start_at"))
            item_end = _parse_dt(item.get("end_at"))
            if item_start is None or item_end is None:
                continue
            if item_start < end_at and item_end > start_at:
                return item
        return None

    def _update_occupied_slots(self):
        if not hasattr(self, "lbl_busy_slots"):
            return

        active_rows = [item for item in self.current_appointments if self._is_active_appointment(item)]
        if not active_rows:
            self.lbl_busy_slots.setText("Horários ocupados: nenhum")
            self.lbl_busy_slots.setStyleSheet("color:#22c55e;font-size:12px;")
            return

        labels = [self._appointment_slot_label(item) for item in active_rows[:6]]
        suffix = f" e mais {len(active_rows) - 6}" if len(active_rows) > 6 else ""
        self.lbl_busy_slots.setText(f"Horários ocupados: {'; '.join(labels)}{suffix}")
        self.lbl_busy_slots.setStyleSheet("color:#fbbf24;font-size:12px;")

    def update_time_availability(self, *_):
        if not hasattr(self, "lbl_time_availability"):
            return

        if self.cmb_professional.currentData() is None or self.cmb_service.currentData() is None:
            self.inp_start_time.setStyleSheet("")
            self.lbl_time_availability.setText("Selecione data, profissional e serviço para validar o horário.")
            self.lbl_time_availability.setStyleSheet("color:#94a3b8;font-size:12px;")
            return

        conflict = self._current_time_conflict()
        if conflict:
            self.inp_start_time.setStyleSheet(
                "QTimeEdit { background-color:#fee2e2;color:#7f1d1d;border:1px solid #ef4444;border-radius:4px; }"
            )
            self.lbl_time_availability.setText(
                f"Ocupado para este profissional: {self._appointment_slot_label(conflict, include_professional=False)}."
            )
            self.lbl_time_availability.setStyleSheet("color:#fecaca;font-size:12px;font-weight:700;")
            return

        self.inp_start_time.setStyleSheet(
            "QTimeEdit { background-color:#16251b;color:#dcfce7;border:1px solid #22c55e;border-radius:4px; }"
        )
        self.lbl_time_availability.setText("Horário disponível para o profissional selecionado.")
        self.lbl_time_availability.setStyleSheet("color:#86efac;font-size:12px;font-weight:700;")

    def _clear_calendar_busy_marks(self):
        empty_format = QTextCharFormat()
        for date_str in self._marked_busy_dates:
            self.calendar.setDateTextFormat(QDate.fromString(date_str, "yyyy-MM-dd"), empty_format)
        self._marked_busy_dates.clear()

    def _sync_calendar_busy_mark(self, selected: QDate, rows: list[dict]):
        date_str = selected.toString("yyyy-MM-dd")
        has_active = any(self._is_active_appointment(item) for item in rows)
        if has_active:
            self.calendar.setDateTextFormat(selected, self._calendar_busy_format)
            self._marked_busy_dates.add(date_str)
            return

        self.calendar.setDateTextFormat(selected, QTextCharFormat())
        self._marked_busy_dates.discard(date_str)

    def refresh_calendar_busy_days(self, *_):
        if not hasattr(self, "calendar"):
            return

        first_day = QDate(self.calendar.yearShown(), self.calendar.monthShown(), 1)
        last_day = first_day.addMonths(1).addDays(-1)
        try:
            rows = self.client.list_beauty_appointments_range(
                first_day.toString("yyyy-MM-dd"),
                last_day.toString("yyyy-MM-dd"),
            )
        except Exception:
            return

        self._clear_calendar_busy_marks()
        busy_dates: set[str] = set()
        for item in rows:
            if not self._is_active_appointment(item):
                continue
            start_at = _parse_dt(item.get("start_at"))
            date_str = start_at.strftime("%Y-%m-%d") if start_at else str(item.get("start_at") or "")[:10]
            if date_str:
                busy_dates.add(date_str)

        for date_str in busy_dates:
            self.calendar.setDateTextFormat(QDate.fromString(date_str, "yyyy-MM-dd"), self._calendar_busy_format)
        self._marked_busy_dates = busy_dates

    def _update_combos(self):
        current_prof = self.cmb_professional.currentData()
        current_service = self.cmb_service.currentData()
        self.cmb_professional.clear()
        for item in self.professionals:
            if item.get("active", True):
                self.cmb_professional.addItem(item.get("name", ""), item.get("id"))
        self.cmb_service.clear()
        for item in self.services:
            if item.get("active", True):
                label = f"{item.get('description', '')} - {_money(item.get('price', 0))}"
                self.cmb_service.addItem(label, item.get("id"))
        for combo, current in ((self.cmb_professional, current_prof), (self.cmb_service, current_service)):
            if current is None:
                continue
            index = combo.findData(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        self.update_time_availability()

    def load_professionals(self):
        try:
            self.professionals = self.client.list_beauty_professionals()
            self.table_professionals.setRowCount(0)
            for item in self.professionals:
                row = self.table_professionals.rowCount()
                self.table_professionals.insertRow(row)
                values = [
                    item.get("id"),
                    item.get("name"),
                    item.get("specialty"),
                    item.get("phone"),
                    f"{float(item.get('commission_rate') or 0):.2f}%",
                    item.get("work_days"),
                    item.get("work_hours"),
                    _money(item.get("sales_goal", 0)),
                ]
                for col, value in enumerate(values):
                    self.table_professionals.setItem(row, col, QTableWidgetItem(str(value or "")))
            self._update_combos()
        except Exception as exc:
            QMessageBox.critical(self, "Profissionais", f"Falha ao carregar profissionais: {_error_message(exc)}")

    def load_services(self):
        try:
            self.services = self.client.list_beauty_services()
            self.table_services.setRowCount(0)
            for item in self.services:
                row = self.table_services.rowCount()
                self.table_services.insertRow(row)
                values = [
                    item.get("id"),
                    item.get("description"),
                    f"{item.get('duration_minutes', 0)} min",
                    _money(item.get("price", 0)),
                    f"{float(item.get('commission_rate') or 0):.2f}%",
                ]
                for col, value in enumerate(values):
                    self.table_services.setItem(row, col, QTableWidgetItem(str(value or "")))
            self._update_combos()
        except Exception as exc:
            QMessageBox.critical(self, "Serviços", f"Falha ao carregar serviços: {_error_message(exc)}")

    def load_appointments(self, *_):
        selected = self.calendar.selectedDate()
        self.lbl_agenda_date.setText(f"Agenda de {selected.toString('dd/MM/yyyy')}")
        try:
            rows = self.client.list_beauty_appointments(self._selected_date())
            self.current_appointments = rows
            self.table_appointments.setRowCount(0)
            for item in rows:
                row = self.table_appointments.rowCount()
                self.table_appointments.insertRow(row)
                values = [
                    f"{_format_dt(item.get('start_at'))} - {_format_dt(item.get('end_at'))}",
                    item.get("client_name"),
                    item.get("professional_name"),
                    item.get("service_description"),
                    item.get("status"),
                    _money(item.get("service_price", 0)),
                    item.get("client_phone"),
                    item.get("notes"),
                    item.get("id"),
                ]
                color = QColor(STATUS_COLORS.get(item.get("status"), "#ffffff"))
                for col, value in enumerate(values):
                    cell = QTableWidgetItem(str(value or ""))
                    cell.setBackground(color)
                    cell.setForeground(QBrush(QColor("#111827")))
                    if col in (0, 4, 5):
                        cell.setTextAlignment(Qt.AlignCenter)
                    self.table_appointments.setItem(row, col, cell)
            self._sync_calendar_busy_mark(selected, rows)
            self._update_occupied_slots()
            self.update_time_availability()
        except Exception as exc:
            self.current_appointments = []
            self._update_occupied_slots()
            self.update_time_availability()
            QMessageBox.critical(self, "Agenda", f"Falha ao carregar agenda: {_error_message(exc)}")

    def load_payments(self, *_):
        start, end = self._selected_month_bounds()
        try:
            rows = self.client.list_beauty_payments(
                start.toString("yyyy-MM-dd"),
                end.toString("yyyy-MM-dd"),
            )
            self.current_payments = rows
            self.table_payments.setRowCount(0)
            for item in rows:
                row = self.table_payments.rowCount()
                self.table_payments.insertRow(row)
                values = [
                    _format_date(item.get("paid_at")),
                    item.get("description"),
                    item.get("category"),
                    _money(item.get("amount", 0)),
                    item.get("notes"),
                    item.get("id"),
                ]
                for col, value in enumerate(values):
                    cell = QTableWidgetItem(str(value or ""))
                    if col in (0, 3):
                        cell.setTextAlignment(Qt.AlignCenter)
                    self.table_payments.setItem(row, col, cell)
        except Exception as exc:
            self.current_payments = []
            self.table_payments.setRowCount(0)
            if _is_api_unavailable(exc):
                if not self._payments_api_warning_shown:
                    self._payments_api_warning_shown = True
                    print(f"Aviso pagamentos: API local indisponivel temporariamente: {_error_message(exc)}")
                return
            QMessageBox.critical(self, "Pagamentos", f"Falha ao carregar pagamentos: {_error_message(exc)}")

    def clear_payment_form(self):
        self.inp_payment_description.clear()
        self.cmb_payment_category.setCurrentIndex(0)
        self.inp_payment_amount.setValue(0)
        self.inp_payment_date.setDate(QDate.currentDate())
        self.inp_payment_notes.clear()

    def create_appointment(self):
        if self.cmb_professional.currentData() is None or self.cmb_service.currentData() is None:
            QMessageBox.warning(self, "Agenda", "Cadastre pelo menos um profissional e um serviço.")
            return
        client_name = self.inp_client_name.text().strip()
        if not client_name:
            QMessageBox.warning(self, "Agenda", "Informe o nome do cliente.")
            return
        conflict = self._current_time_conflict()
        if conflict:
            QMessageBox.warning(
                self,
                "Horário ocupado",
                f"Este profissional já tem agendamento das {self._appointment_slot_label(conflict, False)}.",
            )
            return
        date_str = self._selected_date()
        time_str = self.inp_start_time.time().toString("HH:mm")
        payload = {
            "client_name": client_name,
            "client_phone": self.inp_client_phone.text().strip() or None,
            "client_document": self.inp_client_doc.text().strip() or None,
            "professional_id": self.cmb_professional.currentData(),
            "service_id": self.cmb_service.currentData(),
            "start_at": f"{date_str}T{time_str}:00",
            "status": self.cmb_new_status.currentText(),
            "notes": self.inp_notes.toPlainText().strip() or None,
        }
        try:
            self.client.create_beauty_appointment(payload)
            self.inp_client_name.clear()
            self.inp_client_phone.clear()
            self.inp_client_doc.clear()
            self.inp_notes.clear()
            self.load_appointments()
            self.refresh_calendar_busy_days()
            self.refresh_financial_summary()
            self._emit_bus_event("beauty_appointments_changed", {"action": "created"})
        except Exception as exc:
            QMessageBox.critical(self, "Agenda", f"Falha ao agendar: {_error_message(exc)}")

    def create_payment(self):
        description = self.inp_payment_description.text().strip()
        if not description:
            QMessageBox.warning(self, "Pagamentos", "Informe a descrição do pagamento.")
            return
        if self.inp_payment_amount.value() <= 0:
            QMessageBox.warning(self, "Pagamentos", "Informe um valor maior que zero.")
            return

        payment_date = self.inp_payment_date.date().toString("yyyy-MM-dd")
        payload = {
            "description": description,
            "category": self.cmb_payment_category.currentText() or None,
            "amount": self.inp_payment_amount.value(),
            "paid_at": f"{payment_date}T00:00:00",
            "notes": self.inp_payment_notes.toPlainText().strip() or None,
        }
        try:
            self.client.create_beauty_payment(payload)
            self.clear_payment_form()
            self.load_payments()
            self.refresh_financial_summary()
            self._emit_bus_event("beauty_payments_changed", {"action": "created"})
        except Exception as exc:
            QMessageBox.critical(self, "Pagamentos", f"Falha ao registrar pagamento: {_error_message(exc)}")

    def update_selected_status(self):
        appointment_id = self._current_id(self.table_appointments, 8)
        if appointment_id is None:
            QMessageBox.warning(self, "Agenda", "Selecione um agendamento.")
            return
        try:
            self.client.update_beauty_appointment_status(appointment_id, self.cmb_status_update.currentText())
            self.load_appointments()
            self.refresh_calendar_busy_days()
            self.refresh_financial_summary()
            self._emit_bus_event("beauty_appointments_changed", {"action": "status_updated", "id": appointment_id})
        except Exception as exc:
            QMessageBox.critical(self, "Agenda", f"Falha ao atualizar status: {_error_message(exc)}")

    def delete_selected_appointment(self):
        appointment_id = self._current_id(self.table_appointments, 8)
        if appointment_id is None:
            QMessageBox.warning(self, "Agenda", "Selecione um agendamento.")
            return
        if QMessageBox.question(self, "Agenda", "Excluir este agendamento?") != QMessageBox.Yes:
            return
        try:
            self.client.delete_beauty_appointment(appointment_id)
            self.load_appointments()
            self.refresh_calendar_busy_days()
            self.refresh_financial_summary()
            self._emit_bus_event("beauty_appointments_changed", {"action": "deleted", "id": appointment_id})
        except Exception as exc:
            QMessageBox.critical(self, "Agenda", f"Falha ao excluir: {_error_message(exc)}")

    def delete_selected_payment(self):
        payment_id = self._current_id(self.table_payments, 5)
        if payment_id is None:
            QMessageBox.warning(self, "Pagamentos", "Selecione um pagamento.")
            return
        if QMessageBox.question(self, "Pagamentos", "Excluir este pagamento?") != QMessageBox.Yes:
            return
        try:
            self.client.delete_beauty_payment(payment_id)
            self.load_payments()
            self.refresh_financial_summary()
            self._emit_bus_event("beauty_payments_changed", {"action": "deleted", "id": payment_id})
        except Exception as exc:
            QMessageBox.critical(self, "Pagamentos", f"Falha ao excluir pagamento: {_error_message(exc)}")

    def open_selected_whatsapp(self):
        row = self.table_appointments.currentRow()
        if row < 0:
            QMessageBox.warning(self, "WhatsApp", "Selecione um agendamento.")
            return
        phone = self.table_appointments.item(row, 6).text() if self.table_appointments.item(row, 6) else ""
        phone = re.sub(r"\D", "", phone)
        if not phone:
            QMessageBox.warning(self, "WhatsApp", "Este agendamento não tem telefone.")
            return
        if len(phone) <= 11 and not phone.startswith("55"):
            phone = "55" + phone
        client = self.table_appointments.item(row, 1).text()
        hour = self.table_appointments.item(row, 0).text()
        service = self.table_appointments.item(row, 3).text()
        msg = quote(f"Olá {client}, confirmando seu horário de {service} em {self.calendar.selectedDate().toString('dd/MM/yyyy')} às {hour}.")
        QDesktopServices.openUrl(QUrl(f"https://wa.me/{phone}?text={msg}"))

    def save_professional(self):
        name = self.inp_prof_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Profissionais", "Nome é obrigatório.")
            return
        payload = {
            "name": name,
            "specialty": self.inp_prof_specialty.text().strip() or None,
            "phone": self.inp_prof_phone.text().strip() or None,
            "work_days": self.inp_prof_days.text().strip() or None,
            "work_hours": self.inp_prof_hours.text().strip() or None,
            "commission_rate": self.inp_prof_commission.value(),
            "sales_goal": self.inp_prof_goal.value(),
            "active": self.chk_prof_active.isChecked(),
        }
        try:
            if self.prof_id:
                self.client.update_beauty_professional(self.prof_id, payload)
            else:
                self.client.create_beauty_professional(payload)
            self.clear_professional_form()
            self.load_professionals()
            self._emit_bus_event("beauty_catalog_changed", {"entity": "professional"})
        except Exception as exc:
            QMessageBox.critical(self, "Profissionais", f"Falha ao salvar: {_error_message(exc)}")

    def clear_professional_form(self):
        self.prof_id = None
        self.inp_prof_name.clear()
        self.inp_prof_specialty.clear()
        self.inp_prof_phone.clear()
        self.inp_prof_days.clear()
        self.inp_prof_hours.clear()
        self.inp_prof_commission.setValue(0)
        self.inp_prof_goal.setValue(0)
        self.chk_prof_active.setChecked(True)

    def load_professional_into_form(self, *_):
        professional_id = self._current_id(self.table_professionals)
        if professional_id is None:
            return
        item = next((p for p in self.professionals if int(p.get("id")) == professional_id), None)
        if not item:
            return
        self.prof_id = professional_id
        self.inp_prof_name.setText(item.get("name") or "")
        self.inp_prof_specialty.setText(item.get("specialty") or "")
        self.inp_prof_phone.setText(item.get("phone") or "")
        self.inp_prof_days.setText(item.get("work_days") or "")
        self.inp_prof_hours.setText(item.get("work_hours") or "")
        self.inp_prof_commission.setValue(float(item.get("commission_rate") or 0))
        self.inp_prof_goal.setValue(float(item.get("sales_goal") or 0))
        self.chk_prof_active.setChecked(bool(item.get("active", True)))

    def delete_selected_professional(self):
        professional_id = self._current_id(self.table_professionals)
        if professional_id is None:
            QMessageBox.warning(self, "Profissionais", "Selecione um profissional.")
            return
        if QMessageBox.question(self, "Profissionais", "Excluir este profissional?") != QMessageBox.Yes:
            return
        try:
            self.client.delete_beauty_professional(professional_id)
            self.clear_professional_form()
            self.load_professionals()
            self._emit_bus_event("beauty_catalog_changed", {"entity": "professional", "action": "deleted", "id": professional_id})
        except Exception as exc:
            QMessageBox.critical(self, "Profissionais", f"Falha ao excluir: {_error_message(exc)}")

    def save_service(self):
        description = self.inp_service_description.text().strip()
        if not description:
            QMessageBox.warning(self, "Serviços", "Descrição é obrigatória.")
            return
        payload = {
            "description": description,
            "duration_minutes": self.inp_service_duration.value(),
            "price": self.inp_service_price.value(),
            "commission_rate": self.inp_service_commission.value(),
            "active": self.chk_service_active.isChecked(),
        }
        try:
            if self.service_id:
                self.client.update_beauty_service(self.service_id, payload)
            else:
                self.client.create_beauty_service(payload)
            self.clear_service_form()
            self.load_services()
            self._emit_bus_event("beauty_catalog_changed", {"entity": "service"})
        except Exception as exc:
            QMessageBox.critical(self, "Serviços", f"Falha ao salvar: {_error_message(exc)}")

    def clear_service_form(self):
        self.service_id = None
        self.inp_service_description.clear()
        self.inp_service_duration.setValue(60)
        self.inp_service_price.setValue(0)
        self.inp_service_commission.setValue(0)
        self.chk_service_active.setChecked(True)

    def load_service_into_form(self, *_):
        service_id = self._current_id(self.table_services)
        if service_id is None:
            return
        item = next((s for s in self.services if int(s.get("id")) == service_id), None)
        if not item:
            return
        self.service_id = service_id
        self.inp_service_description.setText(item.get("description") or "")
        self.inp_service_duration.setValue(int(item.get("duration_minutes") or 60))
        self.inp_service_price.setValue(float(item.get("price") or 0))
        self.inp_service_commission.setValue(float(item.get("commission_rate") or 0))
        self.chk_service_active.setChecked(bool(item.get("active", True)))

    def delete_selected_service(self):
        service_id = self._current_id(self.table_services)
        if service_id is None:
            QMessageBox.warning(self, "Serviços", "Selecione um serviço.")
            return
        if QMessageBox.question(self, "Serviços", "Excluir este serviço?") != QMessageBox.Yes:
            return
        try:
            self.client.delete_beauty_service(service_id)
            self.clear_service_form()
            self.load_services()
            self._emit_bus_event("beauty_catalog_changed", {"entity": "service", "action": "deleted", "id": service_id})
        except Exception as exc:
            QMessageBox.critical(self, "Serviços", f"Falha ao excluir: {_error_message(exc)}")
