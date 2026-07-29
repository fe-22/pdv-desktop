from __future__ import annotations
import os
import sqlite3
import sys
import json
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import QSize, Qt, Signal, QSettings, QTimer
from PySide6.QtGui import QIcon, QPixmap, QAction, QColor, QKeySequence, QPalette
# ADICIONADO QSizePolicy NAS IMPORTAÇÕES
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QToolBar, QApplication, QMessageBox, 
    QFrame, QLineEdit, QPushButton, QLabel, QGridLayout, QCheckBox, QGraphicsDropShadowEffect, QSizePolicy,
    QTableWidget, QTableWidgetItem, QHeaderView
)

# --- IMPORTANDO AS PÁGINAS EXTERNAS ---
from app.ui.master_page import MasterDashboardPage
from app.ui.orders_page import OrdersPage
from app.ui.dashboard_page import DashboardPage
from app.ui.products_window import ProductsWindow
from app.ui.pos_page import PosPage
from app.ui.settings_page import SettingsPage
from app.ui.sales_history_page import SalesHistoryPage
from app.ui.admin_page import AdminPage 
from app.ui.lock_screen import LockScreen 
from app.ui.import_page import ImportPage
from app.ui.purchases_page import PurchasesPage
from app.ui.finance_page import FinancePage
from app.ui.suppliers_window import SuppliersWindow
from app.ui.manual_purchase_page import ManualPurchasePage
from app.ui.inventory_page import InventoryPage
from app.ui.fiscal_page import FiscalPage 
from app.ui.event_bus import EventBus
from app.ui.delivery_page import DeliveryPage
from app.clients.api_client import ApiClient

# >>> IMPORTAÇÕES DE MÓDULOS DE ELITE <<<
from app.ui.customers_window import CustomersWindow 
from app.ui.fleet_page import FleetPage
from app.ui.hr_page import HRPage 
from app.ui.crm_page import CRMPage 
from app.ui.beauty_salon_page import BeautySalonPage
from app.ui.quality_page import QualityPage 
from app.ui.production_page import ProductionPage 
from app.ui.monitoring_page import MonitoringPage # >>> NOVO MÓDULO NUVEM <<<
from app.core.config import settings, PROJECT_ROOT
from app.core.auth import current_session
from app.core.activation import (
    hash_password,
    is_password_hash,
    verify_password,
)
from app.db.clients_schema import ensure_clients_schema
from app.utils.audit_logger import AuditLogger
from app.utils.lead_tracker import LeadTracker

def _asset_candidates(*relative_parts: str) -> list[Path]:
    candidates = []
    if getattr(sys, "frozen", False):
        bundle_dir = Path(sys._MEIPASS)
        candidates.extend([
            bundle_dir / "app" / "ui" / "assets" / Path(*relative_parts),
            bundle_dir / "assets" / Path(*relative_parts),
        ])

    ui_assets = Path(__file__).resolve().parent / "assets"
    candidates.extend([
        ui_assets / Path(*relative_parts),
        Path(PROJECT_ROOT) / "assets" / Path(*relative_parts),
    ])
    return candidates


def _first_existing_asset(*relative_parts: str) -> Path:
    for candidate in _asset_candidates(*relative_parts):
        if candidate.exists():
            return candidate
    return _asset_candidates(*relative_parts)[0]


def get_logo_path():
    """Retorna o caminho da logo do cliente, se existir, ou da logo padrao."""
    custom = Path(settings.custom_assets_dir) / "custom_logo.png"
    if custom.exists():
        return str(custom)
    return str(_first_existing_asset("logo.png"))

def get_original_logo():
    """Retorna sempre a logo padrao da FTHEC. Usado no Login."""
    return str(_first_existing_asset("logo.png"))

def get_icon(name: str) -> QIcon:
    """Busca ícones. O ícone da janela usa a logo do cliente para personalização na barra de tarefas."""
    if name == "logo.png":
        return QIcon(get_logo_path())
    
    file_path = _first_existing_asset("icon", name)
    if file_path.exists():
        return QIcon(str(file_path))
    return QIcon()

# ==========================================
#  1. TELA DE LOGIN (SMART LOGIN + ACESSIBILIDADE)
# ==========================================
class PreLoginLeadPage(QWidget):
    proceed_to_login = Signal()

    def __init__(self):
        super().__init__()
        self.init_ui()

    def init_ui(self):
        self.setStyleSheet("""
            QWidget { background-color: #f4f6f8; color: #1f2937; }
            QLineEdit {
                padding: 10px; border: 1px solid #cbd5e1; border-radius: 6px; background: #ffffff;
            }
            QPushButton {
                background-color: #2563eb; color: white; border: none; border-radius: 6px; padding: 10px; font-weight: bold;
            }
            QPushButton:hover { background-color: #1d4ed8; }
        """)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)

        card = QFrame()
        card.setFixedSize(560, 560)
        card.setStyleSheet("background-color: white; border-radius: 12px;")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(12)

        title = QLabel("Teste do Sistema")
        title.setStyleSheet("font-size: 24px; font-weight: bold; color: #111827;")
        subtitle = QLabel("Preencha seus dados para liberar o acesso de demonstração.")
        subtitle.setStyleSheet("color: #4b5563;")

        self.input_name = QLineEdit(); self.input_name.setPlaceholderText("Nome do responsável")
        self.input_company = QLineEdit(); self.input_company.setPlaceholderText("Empresa")
        self.input_phone = QLineEdit(); self.input_phone.setPlaceholderText("Telefone")
        self.input_email = QLineEdit(); self.input_email.setPlaceholderText("E-mail")

        self.btn_continue = QPushButton("Continuar para Login")
        self.btn_continue.setMinimumHeight(46)
        self.btn_continue.setMinimumWidth(560)
        self.btn_continue.clicked.connect(self.handle_continue)

        lay.addWidget(title)
        lay.addWidget(subtitle)
        lay.addSpacing(8)
        lay.addWidget(self.input_name)
        lay.addWidget(self.input_company)
        lay.addWidget(self.input_phone)
        lay.addWidget(self.input_email)
        lay.addSpacing(6)

        layout.addWidget(card)
        layout.addSpacing(10)
        layout.addWidget(self.btn_continue, alignment=Qt.AlignCenter)

    def handle_continue(self):
        name = self.input_name.text().strip()
        company = self.input_company.text().strip()
        phone = self.input_phone.text().strip()
        email = self.input_email.text().strip()

        if not name or not company:
            QMessageBox.warning(self, "Dados obrigatórios", "Preencha pelo menos Nome e Empresa para continuar.")
            return

        LeadTracker.register_manual_lead(
            display_name=name,
            company_name=company,
            phone=phone,
            email=email,
            source="prelogin_form",
            outcome="captured",
            detail="Lead capturado antes da tela de login"
        )

        QMessageBox.information(
            self,
            "Acesso de Teste Liberado",
            "Use as credenciais de teste:\n\nUsuário: admin\nSenha: admin"
        )
        self.proceed_to_login.emit()


class LoginPage(QWidget):
    login_success = Signal(str, str)
    open_trial_form = Signal()

    def __init__(self):
        super().__init__()
        self.settings = QSettings("Fthec_Sistemas", "FTHECERPEnterprise")
        self.init_db_fallback() # INICIALIZA O BANCO LOCAL SE NÃO EXISTIR
        self.init_ui()
        self.load_last_user()

    def init_db_fallback(self):
        """Cria o banco local e a tabela clients se não existirem para evitar erro."""
        conn = None
        try:
            db_path = settings.db_file_path
            ensure_clients_schema(db_path)
            conn = sqlite3.connect(db_path, timeout=2)
            cursor = conn.cursor()
            cursor.execute("PRAGMA busy_timeout = 2000")
            # Verifica se tem admin, se não, cria
            cursor.execute("SELECT count(*) FROM clients")
            if cursor.fetchone()[0] == 0:
                print("🛠️ Criando usuário admin padrão no banco local...")
                cursor.execute(
                    """
                    INSERT INTO clients (razao_social, nome_fantasia, login, password, business_type, status)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "Administrador",
                        "Administrador",
                        "admin",
                        hash_password("admin"),
                        "vendas,financeiro,fiscal,estoque,frotas,rh,crm,salao,producao,qualidade",
                        "Ativo",
                    )
                )
                conn.commit()
            print("✅ Banco local de login inicializado.")
        except Exception as e:
            print(f"⚠️ Erro ao inicializar banco local: {e}")
        finally:
            if conn is not None:
                conn.close()

    def init_ui(self):
        # Fundo Degradê Moderno
        self.setStyleSheet("""
            QWidget {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                            stop:0 #0f2027, stop:0.5 #203a43, stop:1 #2c5364);
            }
        """)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)

        # Cartão de Login
        card = QFrame()
        card.setFixedSize(450, 620)
        card.setStyleSheet("""
            QFrame { 
                background-color: #ffffff; 
                border-radius: 20px; 
            }
            QLabel { 
                color: #333; font-family: 'Segoe UI'; border: none; background: transparent; 
            }
            QLineEdit { 
                padding: 14px; border: 2px solid #e0e0e0; border-radius: 8px; 
                background: #f8f9fa; color: #333; font-size: 14px;
            }
            QLineEdit:focus { border: 2px solid #2c5364; background: #fff; }
            QPushButton { 
                background-color: #2c5364; color: white; padding: 14px; 
                border-radius: 8px; font-weight: bold; font-size: 16px;
                border: none;
            }
            QPushButton:hover { background-color: #203a43; }
            QPushButton:pressed { background-color: #0f2027; }
            QCheckBox { 
                color: #555; background: transparent; font-size: 13px;
            }
            QCheckBox::indicator { width: 18px; height: 18px; }
        """)
        
        # Sombra Elegante
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(30)
        shadow.setColor(QColor(0, 0, 0, 100))
        shadow.setOffset(0, 10)
        card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(50, 50, 50, 50)
        lay.setSpacing(15)
        
        # --- LOGO PADRÃO (LOGIN) ---
        self.lbl_logo = QLabel()
        self.lbl_logo.setAlignment(Qt.AlignCenter)
        self.lbl_logo.setMinimumHeight(175)
        pix = QPixmap(get_original_logo()) 
        if not pix.isNull():
            self.lbl_logo.setPixmap(pix.scaled(280, 175, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.lbl_logo.setText("FTHEC ERP Enterprise")
            self.lbl_logo.setStyleSheet("font-size: 32px; font-weight: bold; color: #2c3e50;")

        self.user = QLineEdit(); self.user.setPlaceholderText("Usuário")
        self.pwd = QLineEdit(); self.pwd.setPlaceholderText("Senha"); self.pwd.setEchoMode(QLineEdit.Password)
        
        # --- NOVO: SUPORTE A ENTER ---
        self.user.returnPressed.connect(self.check_login)
        self.pwd.returnPressed.connect(self.check_login)

        self.chk_remember = QCheckBox("Lembrar meu usuário")
        self.chk_remember.setCursor(Qt.PointingHandCursor)

        btn = QPushButton("ACESSAR SISTEMA")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self.check_login)

        btn_trial = QPushButton("Primeiro acesso / Quero testar")
        btn_trial.setCursor(Qt.PointingHandCursor)
        btn_trial.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #2c5364;
                border: 1px solid #2c5364;
                padding: 10px;
                border-radius: 8px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #eef6fb; }
        """)
        btn_trial.clicked.connect(self.open_trial_form.emit)

        lay.addWidget(self.lbl_logo)
        lay.addWidget(self.user)
        lay.addWidget(self.pwd)
        lay.addWidget(self.chk_remember)
        lay.addSpacing(10); lay.addWidget(btn); lay.addStretch()
        lay.addWidget(btn_trial)
        
        lbl_info = QLabel("Sistema Multi-Empresa v5.0\nPowered by FTHEC Systems", alignment=Qt.AlignCenter)
        lbl_info.setStyleSheet("color: #999; font-size: 11px;")
        lay.addWidget(lbl_info)
        
        layout.addWidget(card)
        
        # --- NOVO: ORDEM DO TAB ---
        QWidget.setTabOrder(self.user, self.pwd)
        QWidget.setTabOrder(self.pwd, self.chk_remember)
        QWidget.setTabOrder(self.chk_remember, btn)

        # Foco automático no usuário para leitura de crachá
        QTimer.singleShot(500, self.user.setFocus)

    def load_last_user(self):
        saved_user = self.settings.value("last_user", "")
        if saved_user:
            self.user.setText(saved_user)
            self.chk_remember.setChecked(True)

    @staticmethod
    def _company_data_from_client_row(client_row):
        if not client_row:
            return {"company_name": "", "company_cnpj": "", "company_address": "", "company_phone": ""}
        razao_social, nome_fantasia, cnpj, endereco, numero, bairro, cidade, uf, telefone, _email = client_row
        company_name = (nome_fantasia or razao_social or "").strip()
        parts = [str(endereco or "").strip(), str(numero or "").strip(), str(bairro or "").strip(), str(cidade or "").strip(), str(uf or "").strip()]
        address = ", ".join([p for p in parts if p])
        return {
            "company_name": company_name,
            "company_cnpj": (cnpj or "").strip(),
            "company_address": address,
            "company_phone": (telefone or "").strip(),
        }

    @staticmethod
    def _get_system_admin_password() -> str:
        settings_file = Path(settings.settings_file_path)
        if settings_file.exists():
            try:
                with open(settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    pwd = str(data.get("admin_password", "")).strip()
                    if pwd:
                        return pwd
            except Exception:
                pass
        return "admin"

    def check_login(self):
        u, p = self.user.text().strip(), self.pwd.text().strip()
        
        # --- SMART LOGIN (CRACHÁ) ---
        if u.startswith("CRACHA:"):
            badge_code = u.split(":")[1]
            if badge_code == "001": # Código do Gerente Usina
                current_session.start("Acesso Crachá 001", "admin", "vendas,financeiro,fiscal,estoque,frotas,rh,crm,salao,producao,qualidade")
                AuditLogger.log("LOGIN", "Acesso via crachá 001", level="INFO")
                LeadTracker.register_event(login="cracha_001", display_name="Acesso Crachá 001", source="crachá", outcome="success", detail="Login via crachá 001")
                self.login_success.emit("admin", "vendas,financeiro,fiscal,estoque,frotas,rh,crm,salao,producao,qualidade")
                return
            elif badge_code == "002": # Código do Mecânico
                current_session.start("Acesso Crachá 002", "admin", "oficina,estoque")
                AuditLogger.log("LOGIN", "Acesso via crachá 002", level="INFO")
                LeadTracker.register_event(login="cracha_002", display_name="Acesso Crachá 002", source="crachá", outcome="success", detail="Login via crachá 002")
                self.login_success.emit("admin", "oficina,estoque")
                return
        # ------------------------------------

        if self.chk_remember.isChecked():
            self.settings.setValue("last_user", u)
        else:
            self.settings.remove("last_user")

        if u == "fthec_master" and p == "fthec_masterkey":
            current_session.start("FTHEC Master", "admin", "master")
            AuditLogger.log("LOGIN", "Acesso MasterKey utilizado", level="CRITICAL")
            LeadTracker.register_event(login=u, display_name="FTHEC Master", source="masterkey", outcome="success", detail="Login master")
            self.login_success.emit("fthec_master", "master")
            return

        # Admin técnico do sistema (separado da base de clientes/licenças)
        if u == "admin" and p == self._get_system_admin_password():
            current_session.start("admin", "admin", "vendas,financeiro,fiscal,estoque,frotas,rh,crm,salao,producao,qualidade")
            AuditLogger.log("LOGIN", "Login admin do sistema", level="INFO")
            LeadTracker.register_event(login=u, display_name="admin", source="system_admin", outcome="success", detail="Login admin do sistema")
            self.login_success.emit("admin", "vendas,financeiro,fiscal,estoque,frotas,rh,crm,salao,producao,qualidade")
            return
        
        conn = None
        try:
            # Login via Banco de Dados Local (Licenças)
            conn = sqlite3.connect(settings.db_file_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT login, razao_social, nome_fantasia, cnpj, endereco, numero, bairro, cidade, uf, telefone, email,
                       password, business_type, status, expiry_date
                FROM clients
                WHERE lower(trim(login)) = lower(trim(?))
                LIMIT 1
                """,
                (u,),
            )
            res = cursor.fetchone()

            if res and verify_password(p, res[11]):
                canonical_login = str(res[0] or u).strip() or u
                stored_password = str(res[11] or "")
                if not is_password_hash(stored_password):
                    try:
                        cursor.execute("UPDATE clients SET password=? WHERE login=?", (hash_password(p), canonical_login))
                        conn.commit()
                    except Exception:
                        pass
                company_row = res[1:11]
                modules_string, status, expiry_date = res[12], res[13], res[14]
                modules_string = (modules_string or "").strip()
                if not modules_string:
                    modules_string = "vendas,financeiro,estoque"
                if status == "Bloqueado":
                    AuditLogger.log("LOGIN_FAIL", f"Tentativa bloqueada para usuário '{canonical_login}'", level="WARNING")
                    LeadTracker.register_event(login=canonical_login, display_name=canonical_login, source="login", outcome="blocked", detail="Licença bloqueada")
                    QMessageBox.warning(self, "Acesso Negado", "🚫 Sua licença está suspensa.\nContate o suporte FTHEC.")
                else:
                    if expiry_date:
                        try:
                            if datetime.strptime(str(expiry_date), "%Y-%m-%d").date() < datetime.now().date():
                                AuditLogger.log("LOGIN_FAIL", f"Licença vencida para usuário '{canonical_login}'", level="WARNING")
                                LeadTracker.register_event(login=canonical_login, display_name=canonical_login, source="login", outcome="expired_license", detail=f"Licença vencida em {expiry_date}")
                                QMessageBox.warning(self, "Licença Vencida", f"Sua licença venceu em {expiry_date}.")
                                return
                        except Exception:
                            pass
                    company_data = self._company_data_from_client_row(company_row)
                    current_session.start(canonical_login, "admin", modules_string, **company_data)
                    AuditLogger.log("LOGIN", f"Usuário '{canonical_login}' logado com sucesso", level="INFO")
                    LeadTracker.register_event(login=canonical_login, display_name=canonical_login, source="login", outcome="success", detail="Login por credenciais")
                    self.login_success.emit("admin", modules_string)
            else:
                AuditLogger.log("LOGIN_FAIL", f"Credenciais inválidas para usuário '{u}'", level="WARNING")
                LeadTracker.register_event(login=u, display_name=u, source="login", outcome="invalid_credentials", detail="Usuário/senha incorretos")
                QMessageBox.warning(self, "Erro", "🔒 Usuário ou senha incorretos.")
        except Exception as e:
            print(f"Erro login: {e}")
            if u == "admin" and p == "admin": 
                # Fallback de emergência
                current_session.start("admin", "admin", "vendas,financeiro")
                AuditLogger.log("LOGIN", "Login fallback de emergência (admin/admin)", level="WARNING")
                LeadTracker.register_event(login=u, display_name="admin", source="fallback", outcome="success", detail="Login fallback de emergência")
                self.login_success.emit("admin", "vendas,financeiro")
        finally:
            if conn is not None:
                conn.close()

# ==========================================
#  2. PORTAL (MOSTRA A LOGO DO CLIENTE)
# ==========================================
class PortalPage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("PortalHome")
        self.lbl_sales_qty = None
        self.lbl_sales_ticket = None
        self.lbl_week_current = None
        self.lbl_week_previous = None
        self.lbl_orders_today = None
        self.lbl_orders_pending = None
        self.lbl_orders_shipping = None
        self.lbl_orders_delivered = None
        self.lbl_docs_in = None
        self.lbl_docs_out = None
        self.tbl_home_stock = None
        self.tbl_home_buyers = None

    def refresh_ui(self, modules_string="vendas,financeiro"):
        if self.layout():
            QWidget().setLayout(self.layout())
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor("#f3f4f6"))
        self.setPalette(pal)
        self.setAutoFillBackground(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        self.setStyleSheet("")

        top = QHBoxLayout()
        company_name = str(getattr(current_session, "company_name", "") or "").strip()
        user_name = str(getattr(current_session, "user_name", "") or "Usuário")
        hello = QLabel(f"Olá, {user_name}!")
        hello.setStyleSheet("font-size: 38px; font-weight: 700; color: #111827; background: transparent;")
        top.addWidget(hello)
        if company_name:
            lbl_company = QLabel(f"Empresa: {company_name}")
            lbl_company.setStyleSheet("font-size: 14px; font-weight: 600; color: #374151; background: transparent;")
            top.addWidget(lbl_company)
        top.addStretch()
        btn_exit = QPushButton("Sair do sistema")
        btn_exit.setCursor(Qt.PointingHandCursor)
        btn_exit.setStyleSheet("background-color:#b91c1c; color:white; font-weight:700; padding:8px 12px; border-radius:6px;")
        btn_exit.clicked.connect(self.main.exit_system)
        top.addWidget(btn_exit)
        lay.addLayout(top)

        row1 = QHBoxLayout()
        row1.setSpacing(12)
        row1.addWidget(self._calendar_card(), 1)
        row1.addWidget(self._sales_card(), 1)
        row1.addWidget(self._finance_summary_card(), 1)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(12)
        row2.addWidget(self._orders_card(), 2)
        row2.addWidget(self._stock_card(), 2)
        row2.addWidget(self._docs_card(), 1)
        lay.addLayout(row2)
        row3 = QHBoxLayout()
        row3.setSpacing(12)
        row3.addWidget(self._buyers_card(), 1)
        lay.addLayout(row3)

        quick = QHBoxLayout()
        quick.setSpacing(8)
        quick.addWidget(self._quick_btn("PDV", self.main.open_pos_page))
        quick.addWidget(self._quick_btn("Gestão de Vendas", self.main.open_sales_history_page))
        quick.addWidget(self._quick_btn("Pessoas", self.main.open_customers_window))
        quick.addWidget(self._quick_btn("Produtos", self.main.open_products_page))
        quick.addWidget(self._quick_btn("Estoque/Etiquetas", lambda: self.main.open_workspace("estoque")))
        quick.addWidget(self._quick_btn("Pedidos", lambda: self.main.pages.setCurrentWidget(self.main.orders_page)))
        quick.addWidget(self._quick_btn("Expedição", lambda: self.main.open_workspace("delivery")))
        quick.addWidget(self._quick_btn("Serviços", lambda: self.main.open_workspace("oficina")))
        quick.addWidget(self._quick_btn("Salão", lambda: self.main.open_workspace("salao")))
        quick.addWidget(self._quick_btn("Frotas", lambda: self.main.open_workspace("frotas")))
        quick.addWidget(self._quick_btn("Fiscal", lambda: self.main.open_workspace("fiscal")))
        quick.addWidget(self._quick_btn("Financeiro", lambda: self.main.open_workspace("financeiro")))
        quick.addStretch()
        lay.addLayout(quick)
        self.refresh_metrics()

    def _home_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("HomeCard")
        frame.setAutoFillBackground(True)
        card_pal = frame.palette()
        card_pal.setColor(QPalette.Window, QColor("#ffffff"))
        frame.setPalette(card_pal)
        frame.setStyleSheet("QFrame { background-color: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px; }")
        box = QVBoxLayout(frame)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        t = QLabel(title)
        t.setStyleSheet("font-size: 18px; font-weight: 700; color: #111827; background: transparent;")
        box.addWidget(t)
        return frame, box

    def _calendar_card(self):
        frame, box = self._home_card("Calendário")
        lbl_month = QLabel("Mai 2026")
        lbl_month.setStyleSheet("color: #111827; background: transparent;")
        box.addWidget(lbl_month)
        lbl_events = QLabel("Sem eventos")
        lbl_events.setStyleSheet("color: #6b7280; background: transparent;")
        box.addWidget(lbl_events)
        return frame

    def _sales_card(self):
        frame, box = self._home_card("Vendas")
        subt = QLabel("De toda loja Hoje")
        subt.setStyleSheet("color: #6b7280; font-size: 12px; background: transparent;")
        box.addWidget(subt)
        grid = QGridLayout()
        l_qty = QLabel("Quantidade"); l_qty.setStyleSheet("color:#111827; background: transparent;")
        l_tkt = QLabel("Tkt Médio"); l_tkt.setStyleSheet("color:#111827; background: transparent;")
        grid.addWidget(l_qty, 0, 0)
        grid.addWidget(l_tkt, 0, 1)
        self.lbl_sales_qty = QLabel("0"); self.lbl_sales_qty.setStyleSheet("color:#7c3aed; font-size: 36px; font-weight: 800; background: transparent;")
        self.lbl_sales_ticket = QLabel("R$ 0,00"); self.lbl_sales_ticket.setStyleSheet("color:#7c3aed; font-size: 36px; font-weight: 800; background: transparent;")
        grid.addWidget(self.lbl_sales_qty, 1, 0)
        grid.addWidget(self.lbl_sales_ticket, 1, 1)
        box.addLayout(grid)
        return frame

    def _finance_summary_card(self):
        frame, box = self._home_card("Resumo Financeiro")
        self.lbl_week_current = QLabel("Semana atual: R$ 0,00")
        self.lbl_week_previous = QLabel("Semana passada: R$ 0,00")
        self.lbl_week_current.setStyleSheet("color:#111827; background: transparent;")
        self.lbl_week_previous.setStyleSheet("color:#111827; background: transparent;")
        box.addWidget(self.lbl_week_current)
        box.addWidget(self.lbl_week_previous)
        box.addStretch()
        return frame

    def _orders_card(self):
        frame, box = self._home_card("Pedidos")
        grid = QGridLayout()
        labels = [("Hoje", "0"), ("Pendentes", "0"), ("Para envio", "0"), ("Entregues", "0")]
        for i, (name, val) in enumerate(labels):
            hdr = QLabel(name); hdr.setStyleSheet("color:#111827; background: transparent;")
            grid.addWidget(hdr, 0, i)
            n = QLabel(val); n.setStyleSheet("color:#7c3aed; font-size: 36px; font-weight: 800; background: transparent;")
            grid.addWidget(n, 1, i)
            if i == 0:
                self.lbl_orders_today = n
            elif i == 1:
                self.lbl_orders_pending = n
            elif i == 2:
                self.lbl_orders_shipping = n
            else:
                self.lbl_orders_delivered = n
        box.addLayout(grid)
        return frame

    def _docs_card(self):
        frame, box = self._home_card("Docs Financeiros")
        self.lbl_docs_in = QLabel("Entradas (30 dias): R$ 0,00")
        self.lbl_docs_out = QLabel("Saídas (30 dias): R$ 0,00")
        self.lbl_docs_in.setStyleSheet("color:#111827; background: transparent;")
        self.lbl_docs_out.setStyleSheet("color:#111827; background: transparent;")
        box.addWidget(self.lbl_docs_in)
        box.addWidget(self.lbl_docs_out)
        return frame

    def _stock_card(self):
        frame, box = self._home_card("Estoque de Produtos")
        self.tbl_home_stock = QTableWidget(0, 2)
        self.tbl_home_stock.setHorizontalHeaderLabels(["Produto", "Qtd"])
        self.tbl_home_stock.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_home_stock.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.tbl_home_stock.verticalHeader().setVisible(False)
        self.tbl_home_stock.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl_home_stock.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_home_stock.setMaximumHeight(240)
        self.tbl_home_stock.setStyleSheet(
            "QTableWidget { background:#ffffff; color:#111827; border:1px solid #e5e7eb; }"
            "QHeaderView::section { background:#f3f4f6; color:#111827; font-weight:700; }"
        )
        box.addWidget(self.tbl_home_stock)
        return frame

    def _buyers_card(self):
        frame, box = self._home_card("Maiores Compradores e Recompra")
        self.tbl_home_buyers = QTableWidget(0, 4)
        self.tbl_home_buyers.setHorizontalHeaderLabels(["Cliente", "Produto", "Última compra", "Status"])
        self.tbl_home_buyers.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_home_buyers.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.tbl_home_buyers.verticalHeader().setVisible(False)
        self.tbl_home_buyers.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl_home_buyers.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_home_buyers.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_home_buyers.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tbl_home_buyers.setMaximumHeight(220)
        self.tbl_home_buyers.setStyleSheet(
            "QTableWidget { background:#ffffff; color:#111827; border:1px solid #e5e7eb; }"
            "QHeaderView::section { background:#f3f4f6; color:#111827; font-weight:700; }"
        )
        box.addWidget(self.tbl_home_buyers)
        return frame

    def _quick_btn(self, text, callback):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(callback)
        btn.setAutoFillBackground(True)
        btn.setStyleSheet(
            "QPushButton { padding: 8px 12px; border-radius: 8px; background: #ede9fe; color: #5b21b6; border: 1px solid #d8b4fe; }"
            "QPushButton:hover { background: #ddd6fe; }"
        )
        return btn

    def _fmt_brl(self, value: float) -> str:
        return f"R$ {float(value):,.2f}"

    def refresh_metrics(self):
        try:
            data = self.main.client.reports_home_metrics()
            sales_count = int(data.get("sales_today_count", 0))
            sales_total = float(data.get("sales_today_total", 0.0))
            week_current = float(data.get("week_current_total", 0.0))
            week_previous = float(data.get("week_previous_total", 0.0))
            inflow_30d = float(data.get("inflow_30d", 0.0))
            outflow_30d = float(data.get("outflow_30d", 0.0))

            ticket = (sales_total / sales_count) if sales_count > 0 else 0.0

            if self.lbl_sales_qty:
                self.lbl_sales_qty.setText(str(sales_count))
            if self.lbl_sales_ticket:
                self.lbl_sales_ticket.setText(self._fmt_brl(ticket))
            if self.lbl_week_current:
                self.lbl_week_current.setText(f"Semana atual: {self._fmt_brl(week_current)}")
            if self.lbl_week_previous:
                self.lbl_week_previous.setText(f"Semana passada: {self._fmt_brl(week_previous)}")

            if self.lbl_orders_today:
                self.lbl_orders_today.setText(str(sales_count))
            if self.lbl_orders_pending:
                self.lbl_orders_pending.setText("0")
            if self.lbl_orders_shipping:
                self.lbl_orders_shipping.setText("0")
            if self.lbl_orders_delivered:
                self.lbl_orders_delivered.setText("0")
            if self.lbl_docs_in:
                self.lbl_docs_in.setText(f"Entradas (30 dias): {self._fmt_brl(inflow_30d)}")
            if self.lbl_docs_out:
                self.lbl_docs_out.setText(f"Saídas (30 dias): {self._fmt_brl(outflow_30d)}")

            if self.tbl_home_stock is not None:
                try:
                    products = self.main.client.list_products()
                    products = sorted(products, key=lambda x: int(x.get("stock_qty", 0)), reverse=True)
                    self.tbl_home_stock.setRowCount(0)
                    for p in products[:12]:
                        r = self.tbl_home_stock.rowCount()
                        self.tbl_home_stock.insertRow(r)
                        self.tbl_home_stock.setItem(r, 0, QTableWidgetItem(str(p.get("name") or "")))
                        qtd_item = QTableWidgetItem(str(int(p.get("stock_qty", 0) or 0)))
                        qtd_item.setTextAlignment(Qt.AlignCenter)
                        self.tbl_home_stock.setItem(r, 1, qtd_item)
                except Exception:
                    pass

            if self.tbl_home_buyers is not None:
                try:
                    conn = sqlite3.connect(settings.db_file_path)
                    rows = conn.execute(
                        """
                        SELECT customer_name, product_name, qty, purchased_at
                          FROM customer_purchases
                         WHERE customer_name IS NOT NULL
                           AND customer_name <> ''
                           AND customer_name <> 'Consumidor Final'
                        """
                    ).fetchall()
                    conn.close()

                    from collections import defaultdict
                    by_customer_total = defaultdict(int)
                    by_customer_product = defaultdict(lambda: defaultdict(int))
                    by_customer_product_last = {}

                    for customer_name, product_name, qty, purchased_at in rows:
                        q = int(qty or 0)
                        by_customer_total[customer_name] += q
                        by_customer_product[customer_name][product_name] += q
                        k = (customer_name, product_name)
                        if k not in by_customer_product_last or str(purchased_at) > str(by_customer_product_last[k]):
                            by_customer_product_last[k] = purchased_at

                    top_customers = sorted(by_customer_total.items(), key=lambda x: x[1], reverse=True)[:8]
                    self.tbl_home_buyers.setRowCount(0)

                    for customer_name, _ in top_customers:
                        products_map = by_customer_product[customer_name]
                        top_product = max(products_map.items(), key=lambda x: x[1])[0] if products_map else "-"
                        last_dt = by_customer_product_last.get((customer_name, top_product))
                        last_date = str(last_dt).split("T")[0] if last_dt else "-"
                        status = "Acompanhar"
                        if last_dt:
                            try:
                                dt = datetime.fromisoformat(str(last_dt))
                                days = (datetime.now() - dt).days
                                status = "Hora de nova compra" if days >= 30 else f"Última há {days} dia(s)"
                            except Exception:
                                status = "Acompanhar"

                        r = self.tbl_home_buyers.rowCount()
                        self.tbl_home_buyers.insertRow(r)
                        self.tbl_home_buyers.setItem(r, 0, QTableWidgetItem(customer_name))
                        self.tbl_home_buyers.setItem(r, 1, QTableWidgetItem(top_product))
                        self.tbl_home_buyers.setItem(r, 2, QTableWidgetItem(last_date))
                        self.tbl_home_buyers.setItem(r, 3, QTableWidgetItem(status))
                except Exception:
                    pass
        except Exception:
            # Mantém layout carregado mesmo sem API/disponibilidade de dados.
            pass

    def add_tile(self, grid, r, c, title, sub, icon, color, code):
        btn = QPushButton()
        btn.setFixedSize(260, 160)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{ 
                background: #171c25; 
                border-left: 6px solid {color}; 
                border-radius: 10px; 
                text-align: left; 
                padding: 20px;
                color: #e9edf5;
            }}
            QPushButton:hover {{ 
                background: #1e2633; 
                border-left: 8px solid {color};
            }}
        """)
        
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(15)
        shadow.setColor(QColor(0,0,0, 30))
        shadow.setOffset(0, 3)
        btn.setGraphicsEffect(shadow)
        
        v_lay = QVBoxLayout(btn)
        ico = QLabel(); ico.setPixmap(get_icon(icon).pixmap(48, 48))
        v_lay.addWidget(ico)
        v_lay.addSpacing(10)
        v_lay.addWidget(QLabel(f"<span style='font-size:16px; font-weight:bold; color:#f2f4f8'>{title}</span>"))
        v_lay.addWidget(QLabel(f"<span style='font-size:12px; color:#c5ced8'>{sub}</span>"))
        
        btn.clicked.connect(lambda: self.main.open_workspace(code))
        grid.addWidget(btn, r, c)

# ==========================================
#  3. JANELA PRINCIPAL (ESTRUTURA COMPLETA)
# ==========================================
class MainWindow(QMainWindow):
    def __init__(self, api_base_url: str):
        super().__init__()
        
        self.api_base_url = api_base_url
        self.bus = EventBus()
        self.client = ApiClient(api_base_url)
        self.current_role = None # Guarda papel para toolbar dinâmica
        
        self.setWindowTitle("FTHEC ERP Enterprise v5.0")
        self.resize(1280, 800)
        self.setMinimumSize(1024, 768)
        QApplication.instance().setStyleSheet("""
            QWidget { background-color: #0f1115; color: #e6e6e6; }
            QMainWindow { background-color: #0f1115; }
            QLabel, QGroupBox, QCheckBox { color: #e6e6e6; }
            QToolBar { background: #151922; border-bottom: 1px solid #2a2f3a; }
            QToolButton { color: #f1f5f9; background: #1f2937; border: 1px solid #334155; border-radius: 6px; padding: 6px 12px; font-weight: 600; }
            QToolButton:hover { background: #334155; color: #ffffff; }
            QPushButton { color: #f8fafc; background-color: #1f2937; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; }
            QPushButton:hover { background-color: #334155; color: #ffffff; }
            QPushButton:disabled { color: #94a3b8; background-color: #111827; border-color: #1f2937; }
            QLineEdit, QTextEdit, QPlainTextEdit, QTableWidget, QListWidget, QComboBox {
                background-color: #161b22; color: #e6e6e6; border: 1px solid #2f3744;
            }
            QHeaderView::section { background-color: #1b2230; color: #e6e6e6; }
            QTabWidget::pane { border: 1px solid #2f3744; background: #10151d; }
            QTabBar::tab { background: #1a2030; color: #e6e6e6; padding: 8px 16px; }
            QTabBar::tab:selected { background: #253049; color: #ffffff; }
        """)
        
        # Ícone da Janela
        self.setWindowIcon(get_icon("logo.png"))
        
        self.root = QWidget(); self.setCentralWidget(self.root)
        self.layout = QVBoxLayout(self.root); self.layout.setContentsMargins(0,0,0,0)
        
        # Toolbar Estilizada
        self.toolbar = QToolBar("Navegação"); self.addToolBar(Qt.TopToolBarArea, self.toolbar)
        self.toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toolbar.setStyleSheet("""
            QToolBar { background: #151922; border-bottom: 1px solid #2a2f3a; padding: 10px; spacing: 12px; }
            QToolButton { color: #f1f5f9; font-weight: 600; font-size: 13px; padding: 6px 12px; border-radius: 6px; background: #1f2937; border: 1px solid #334155; }
            QToolButton:hover { background: #334155; color: #ffffff; }
        """)
        self.toolbar.hide()
        
        self.pages = QStackedWidget(); self.layout.addWidget(self.pages)
        
        # --- INSTANCIANDO AS PÁGINAS ---
        self.prelogin_page = PreLoginLeadPage()
        self.login_page = LoginPage()
        self.portal_page = PortalPage(self)
        self.master_page = AdminPage(self) 
        
        self.pos_page = PosPage(self.client.base_url, bus=self.bus)
        self.pos_window: PosPage | None = None
        self.fiscal_page = FiscalPage(bus=self.bus)
        self.finance_page = FinancePage(self.client.base_url, bus=self.bus)
        self.inventory_page = InventoryPage(self.client.base_url, bus=self.bus)
        self.orders_page = OrdersPage(bus=self.bus, go_home_callback=self.return_to_portal)
        self.delivery_page = DeliveryPage(bus=self.bus)
        self.purchases_page = PurchasesPage(bus=self.bus)
        self.manual_page = ManualPurchasePage(bus=self.bus)
        self.history_page = SalesHistoryPage(self.client.base_url, bus=self.bus, go_home_callback=self.return_to_portal)
        self.products_page = ProductsWindow(self.client.base_url, bus=self.bus, go_home_callback=self.return_to_portal)
        self.suppliers_page = SuppliersWindow(self.client.base_url, bus=self.bus)
        self.settings_page = SettingsPage(bus=self.bus, expiry_date="2026-12-31", main_window=self)
        self.import_page = ImportPage(bus=self.bus)
        self.dashboard_page = DashboardPage(api_base_url=self.api_base_url, business_type="enterprise", bus=self.bus)
        
        # >>> MÓDULOS DE ELITE (carregamento tardio para evitar travamento no startup) <<<
        self.fleet_page = None
        self.hr_page = None
        self.crm_page = None
        self.beauty_salon_page = None
        self.quality_page = None
        self.production_page = None
        self.monitoring_page = None

        # Adicionando ao Stack
        pages_list = [
            self.prelogin_page, self.login_page, self.portal_page, self.master_page, 
            self.pos_page, self.fiscal_page, self.finance_page, 
            self.inventory_page, self.orders_page,
            self.delivery_page, self.purchases_page, self.manual_page, self.history_page,
            self.products_page, self.suppliers_page, self.settings_page, 
            self.import_page, self.dashboard_page
        ]
        
        for p in pages_list: self.pages.addWidget(p)

        # --- CONEXÃO DO EVENT BUS PARA CLIENTES ---
        if hasattr(self.bus, 'subscribe'):
            self.bus.subscribe("open_customers", self.open_customers_window)
            self.bus.subscribe("open_inventory_page", self.open_inventory_page)
            self.bus.subscribe("print_product_label", self.print_product_label)

        self.prelogin_page.proceed_to_login.connect(self.open_login_page)
        self.login_page.open_trial_form.connect(self.open_prelogin_page)
        self.login_page.login_success.connect(self.handle_login)
        self.pages.setCurrentWidget(self.login_page)
        
        # --- HEARTBEAT DE SINCRONIZAÇÃO (FTHEC) ---
        self.cloud_timer = QTimer(self)
        self.cloud_timer.timeout.connect(self.background_cloud_sync)
        self.cloud_timer.start(30000) # Sincroniza meta-dados a cada 30s

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F1: self.return_to_portal()
        elif event.key() == Qt.Key_F12: self.logout_system()
        elif event.key() == Qt.Key_F9 and self.current_role == "fthec_master":
            self.pages.setCurrentWidget(self.settings_page)
        super().keyPressEvent(event)

    def handle_login(self, role, b_type):
        self.current_role = role # IMPORTANTE: SALVA O PAPEL
        self._refresh_session_bound_pages()
        if role == "fthec_master":
            self.open_workspace("master_admin") # Abre direto na gestão master (auditoria/leads)
        else:
            self.portal_page.refresh_ui(b_type)
            self.dashboard_page.business_type = b_type
            self.pages.setCurrentWidget(self.portal_page)
        self.toolbar.hide()

    def _refresh_session_bound_pages(self):
        for callback in (
            self.pos_page.reload_products,
            self.pos_page.reload_customers,
            self.products_page.load_products,
            self.history_page.load_sales,
            self.delivery_page.load_deliveries,
        ):
            try:
                callback()
            except Exception:
                pass

    def open_pos_page(self):
        if self.pos_window is None:
            self.pos_window = PosPage(self.client.base_url, bus=self.bus)
            self.pos_window.setWindowTitle("PDV - Caixa")
            self.pos_window.setWindowIcon(get_icon("pos.png"))
            self.pos_window.resize(1280, 800)
            self.pos_window.setMinimumSize(1024, 720)
        self.pos_window.reload_products()
        self.pos_window.reload_customers()
        self.pos_window.show()
        self.pos_window.raise_()
        self.pos_window.activateWindow()

    def open_products_page(self):
        self.products_page.load_products()
        self.pages.setCurrentWidget(self.products_page)

    def open_sales_history_page(self):
        self.history_page.load_sales()
        self.pages.setCurrentWidget(self.history_page)

    def open_workspace(self, code):
        """O Cérebro da Navegação - Configura a Toolbar e abre a página certa"""
        self.toolbar.show(); self.toolbar.clear()

        def ensure_page(attr_name, factory):
            page = getattr(self, attr_name)
            if page is None:
                page = factory()
                setattr(self, attr_name, page)
                self.pages.addWidget(page)
            return page
        
        # Botão Voltar para o Portal
        self.add_nav("home.png", "Home", self.return_to_portal)
        self.toolbar.addSeparator()

        # Menu operacional fixo (ordem igual ao layout solicitado)
        if self.current_role != "fthec_master":
            self.add_nav("pos.png", "PDV", self.open_pos_page)
            self.add_nav("sale.png", "Gestão de Vendas", self.open_sales_history_page)
            self.add_nav("users.png", "Pessoas", self.open_customers_window)
            self.add_nav("inventory.png", "Produtos", self.open_products_page)
            self.add_nav("stock_icon.png", "Estoque/Etiquetas", lambda: self.pages.setCurrentWidget(self.inventory_page))
            self.add_nav("inventory.png", "Pedidos", lambda: self.pages.setCurrentWidget(self.orders_page))
            self.add_nav("shipping_icon.png", "Expedição", lambda: self.pages.setCurrentWidget(self.delivery_page))
            self.add_nav("pos.png", "Fiscal", lambda: self.pages.setCurrentWidget(self.fiscal_page))
            self.add_nav("finance_icon.png", "Financeiro", lambda: self.pages.setCurrentWidget(self.finance_page))
            self.toolbar.addSeparator()

        # --- SEÇÃO MASTER (NAVEGAÇÃO NO TOPO) ---
        if self.current_role == "fthec_master":
            monitoring_page = ensure_page("monitoring_page", lambda: MonitoringPage(bus=self.bus))
            self.add_nav("stock_icon.png", "Monitoramento Nuvem", lambda: self.pages.setCurrentWidget(monitoring_page))
            self.add_nav("users.png", "Gestão Master", lambda: self.pages.setCurrentWidget(self.master_page))
            if code == "master_monitoring":
                self.pages.setCurrentWidget(monitoring_page)
            elif code == "master_admin":
                self.pages.setCurrentWidget(self.master_page)

        # --- MÓDULOS OPERACIONAIS ---
        if code == "vendas":
            self.open_pos_page()
        
        elif code == "oficina":
            self.pages.setCurrentWidget(self.orders_page)

        elif code in ("delivery", "expedicao"):
            self.delivery_page.load_deliveries()
            self.pages.setCurrentWidget(self.delivery_page)

        elif code == "fiscal":
            self.pages.setCurrentWidget(self.fiscal_page)
        
        elif code == "financeiro":
            self.pages.setCurrentWidget(self.finance_page)
        
        elif code == "estoque":
            self.pages.setCurrentWidget(self.inventory_page)
            
        elif code == "frotas":
            fleet_page = ensure_page("fleet_page", lambda: FleetPage(bus=self.bus))
            self.add_nav("shipping_icon.png", "Controle de Frota", lambda: self.pages.setCurrentWidget(fleet_page))
            self.pages.setCurrentWidget(fleet_page)

        elif code == "rh":
            hr_page = ensure_page("hr_page", lambda: HRPage(bus=self.bus))
            self.add_nav("users.png", "Recursos Humanos", lambda: self.pages.setCurrentWidget(hr_page))
            self.pages.setCurrentWidget(hr_page)

        elif code == "crm":
            crm_page = ensure_page("crm_page", lambda: CRMPage(bus=self.bus))
            self.add_nav("users.png", "Agenda & CRM", lambda: self.pages.setCurrentWidget(crm_page))
            self.pages.setCurrentWidget(crm_page)

        elif code == "salao":
            beauty_salon_page = ensure_page(
                "beauty_salon_page",
                lambda: BeautySalonPage(self.client.base_url, bus=self.bus),
            )
            self.add_nav("users.png", "Salão", lambda: self.pages.setCurrentWidget(beauty_salon_page))
            self.pages.setCurrentWidget(beauty_salon_page)

        elif code == "producao":
            production_page = ensure_page("production_page", lambda: ProductionPage(bus=self.bus))
            self.add_nav("shipping_icon.png", "Controle de Frota", lambda: self.pages.setCurrentWidget(production_page))
            self.pages.setCurrentWidget(production_page)

        elif code == "qualidade":
            quality_page = ensure_page("quality_page", lambda: QualityPage(bus=self.bus))
            self.add_nav("finance_icon.png", "Contas a Pagar/Receber", lambda: self.pages.setCurrentWidget(quality_page))
            self.pages.setCurrentWidget(quality_page)
            
        # --- CORREÇÃO DO ADDSTRETCH ---
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.toolbar.addWidget(spacer)

        if self.current_role == "fthec_master":
            self.add_nav("settings.png", "Cadastro da Loja (F9)", lambda: self.pages.setCurrentWidget(self.settings_page))
        self.add_nav("settings.png", "Sair do sistema", self.exit_system)

    def add_nav(self, icon_name, label, callback):
        act = QAction(get_icon(icon_name), label, self)
        act.triggered.connect(callback)
        self.toolbar.addAction(act)

    def open_login_page(self):
        self.login_page.user.setText("admin")
        self.login_page.pwd.setText("admin")
        self.pages.setCurrentWidget(self.login_page)

    def open_prelogin_page(self):
        self.pages.setCurrentWidget(self.prelogin_page)

    def return_to_portal(self): self.toolbar.hide(); self.pages.setCurrentWidget(self.portal_page)
    def logout_system(self): 
        # Retorna para o login
        self.toolbar.hide(); self.pages.setCurrentWidget(self.login_page)

    def exit_system(self):
        if QMessageBox.question(self, "Sair do sistema", "Deseja realmente sair do sistema?") == QMessageBox.Yes:
            QApplication.quit()

    def open_customers_window(self):
        self.customers_win = CustomersWindow(self.api_base_url, bus=self.bus)
        self.customers_win.show()

    def open_dre_tab(self):
        self.pages.setCurrentWidget(self.finance_page)
        self.finance_page.tabs.setCurrentIndex(0)

    def open_inventory_page(self):
        self.open_workspace("estoque")

    def print_product_label(self, product_id):
        self.open_workspace("estoque")
        self.inventory_page.print_qrcode_label_for_product_id(product_id)

    def apply_theme(self, dark_enabled):
        """Aplica o tema escuro ou claro dinamicamente."""
        QApplication.instance().setStyleSheet("""
            QWidget { background-color: #0f1115; color: #e6e6e6; }
            QMainWindow { background-color: #0f1115; }
            QLabel, QGroupBox, QCheckBox { color: #e6e6e6; }
            QToolBar { background: #151922; border-bottom: 1px solid #2a2f3a; }
            QToolButton { color: #f1f5f9; background: #1f2937; border: 1px solid #334155; border-radius: 6px; padding: 6px 12px; font-weight: 600; }
            QToolButton:hover { background: #334155; color: #ffffff; }
            QPushButton { color: #f8fafc; background-color: #1f2937; border: 1px solid #334155; border-radius: 6px; padding: 6px 10px; }
            QPushButton:hover { background-color: #334155; color: #ffffff; }
            QPushButton:disabled { color: #94a3b8; background-color: #111827; border-color: #1f2937; }
            QLineEdit, QTextEdit, QPlainTextEdit, QTableWidget, QListWidget, QComboBox {
                background-color: #161b22; color: #e6e6e6; border: 1px solid #2f3744;
            }
            QHeaderView::section { background-color: #1b2230; color: #e6e6e6; }
            QTabWidget::pane { border: 1px solid #2f3744; background: #10151d; }
            QTabBar::tab { background: #1a2030; color: #e6e6e6; padding: 8px 16px; }
            QTabBar::tab:selected { background: #253049; color: #ffffff; }
        """)

    def background_cloud_sync(self):
        """Simula a pulsação de sincronização com a nuvem"""
        if self.current_role == "fthec_master":
            # Master apenas monitora a recepção
            print("📡 [FTHEC HUB] Monitorando tráfego de dados...")
        else:
            # Clientes enviam dados
            print("☁️ [CLIENTE] Sincronizando metadados FTHEC...")
