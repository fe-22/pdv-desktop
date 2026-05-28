from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
    QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget, 
    QFrame, QMessageBox, QInputDialog
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
import sqlite3
import re
from app.core.config import settings

class FleetPage(QWidget):
    def __init__(self, bus=None):
        super().__init__()
        self.bus = bus
        self.db_path = settings.db_file_path
        self.init_db()
        self.init_ui()

    def init_db(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT, tipo TEXT, modelo TEXT, placa TEXT, km TEXT, fleet_kind TEXT, status TEXT, operador TEXT
            )
        """)
        cur.execute("PRAGMA table_info(fleet_vehicles)")
        cols = [r[1] for r in cur.fetchall()]
        if "placa" not in cols:
            cur.execute("ALTER TABLE fleet_vehicles ADD COLUMN placa TEXT DEFAULT ''")
        if "fleet_kind" not in cols:
            cur.execute("ALTER TABLE fleet_vehicles ADD COLUMN fleet_kind TEXT DEFAULT 'Própria'")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_drivers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT,
                cnh_categoria TEXT,
                cnh_validade TEXT,
                cursos TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_fuel (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT, veiculo TEXT, litros TEXT, total TEXT, posto TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_km (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT, motorista TEXT, veiculo TEXT, km TEXT, classificacao TEXT, obs TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_maintenance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                veiculo TEXT, tipo TEXT, data_prev TEXT, alvo TEXT, status TEXT, resp TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fleet_fines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT, motorista TEXT, veiculo TEXT, infracao TEXT, valor TEXT, status TEXT
            )
        """)
        conn.commit()
        conn.close()

    @staticmethod
    def _parse_float(text: str, default: float = 0.0) -> float:
        if text is None:
            return default
        cleaned = str(text).strip().replace("R$", "").replace(" ", "")
        cleaned = cleaned.replace(".", "").replace(",", ".")
        cleaned = re.sub(r"[^0-9.\-]", "", cleaned)
        try:
            return float(cleaned)
        except Exception:
            return default

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(15)

        # Cabeçalho Industrial
        header = QHBoxLayout()
        title = QLabel("🚜 Gestão de Frotas & Maquinário")
        title.setStyleSheet("font-size: 24px; font-weight: bold; color: #2c3e50;")
        
        # Status Rápido
        status_frame = QFrame()
        status_frame.setStyleSheet("""
            QFrame { background: #ecf0f1; border-radius: 5px; padding: 5px; }
            QLabel { color: #1f2937; font-weight: 700; background: transparent; }
        """)
        h_status = QHBoxLayout(status_frame)
        self.lbl_fuel_month = QLabel("🔥 Combustível (Mês): <b>0 L</b>")
        h_status.addWidget(self.lbl_fuel_month)
        h_status.addSpacing(20)
        self.lbl_maint_count = QLabel("🔧 Em Manutenção: <b>0 Unidades</b>")
        h_status.addWidget(self.lbl_maint_count)
        
        header.addWidget(title)
        header.addStretch()
        header.addWidget(status_frame)
        layout.addLayout(header)

        # --- ABAS ---
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabBar::tab { height: 40px; width: 150px; font-weight: bold; }
            QTabBar::tab:selected { background: #e67e22; color: white; }
        """)
        
        self.tab_fleet = QWidget()
        self.setup_fleet_tab()
        
        self.tab_fuel = QWidget()
        self.setup_fuel_tab()

        self.tab_drivers = QWidget()
        self.setup_drivers_tab()

        self.tab_km = QWidget()
        self.setup_km_tab()

        self.tab_maintenance = QWidget()
        self.setup_maintenance_tab()

        self.tab_fines = QWidget()
        self.setup_fines_tab()
        
        self.tabs.addTab(self.tab_fleet, "🚛 Veículos e Máquinas")
        self.tabs.addTab(self.tab_fuel, "⛽ Controle de Abastecimento")
        self.tabs.addTab(self.tab_drivers, "👤 Motoristas")
        self.tabs.addTab(self.tab_km, "🛣️ Km Rodado")
        self.tabs.addTab(self.tab_maintenance, "🛠️ Preventiva")
        self.tabs.addTab(self.tab_fines, "🚨 Multas")
        
        layout.addWidget(self.tabs)

    def setup_fleet_tab(self):
        lay = QVBoxLayout(self.tab_fleet)
        lay.setContentsMargins(10, 20, 10, 10)
        
        # Botões de Ação
        tools = QHBoxLayout()
        btn_add = QPushButton("+ Cadastrar Veículo/Máquina")
        btn_add.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold; padding: 10px;")
        btn_add.clicked.connect(self.add_vehicle)
        
        btn_maint = QPushButton("🔧 Enviar para Manutenção")
        btn_maint.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold; padding: 10px;")
        btn_maint.clicked.connect(self.send_maintenance)

        btn_oper = QPushButton("✅ Retornar para Operante")
        btn_oper.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 10px;")
        btn_oper.clicked.connect(self.return_operational)

        btn_driver = QPushButton("👤 Cadastrar Motorista")
        btn_driver.setStyleSheet("background-color: #7c3aed; color: white; font-weight: bold; padding: 10px;")
        btn_driver.clicked.connect(self.add_driver)
        
        tools.addWidget(btn_add)
        tools.addWidget(btn_driver)
        tools.addWidget(btn_maint)
        tools.addWidget(btn_oper)
        tools.addStretch()
        lay.addLayout(tools)
        
        # Tabela
        self.table_fleet = QTableWidget(0, 8)
        self.table_fleet.setHorizontalHeaderLabels(["ID", "Tipo", "Modelo", "Placa", "Horímetro/Km", "Frota", "Status", "Operador"])
        self.table_fleet.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_fleet.setAlternatingRowColors(True)
        lay.addWidget(self.table_fleet)
        
        self.load_fleet_table()

    def setup_fuel_tab(self):
        lay = QVBoxLayout(self.tab_fuel)
        lay.setContentsMargins(10, 20, 10, 10)
        
        tools = QHBoxLayout()
        btn_fuel = QPushButton("⛽ Registrar Abastecimento")
        btn_fuel.setStyleSheet("background-color: #e67e22; color: white; font-weight: bold; padding: 10px;")
        btn_fuel.clicked.connect(self.add_fuel)
        
        tools.addWidget(btn_fuel)
        tools.addStretch()
        lay.addLayout(tools)
        
        self.table_fuel = QTableWidget(0, 5)
        self.table_fuel.setHorizontalHeaderLabels(["Data", "Veículo", "Litros (L)", "Valor Total", "Posto/Bomba"])
        self.table_fuel.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table_fuel)
        
        self.load_fuel_table()

    def setup_km_tab(self):
        lay = QVBoxLayout(self.tab_km)
        lay.setContentsMargins(10, 20, 10, 10)

        tools = QHBoxLayout()
        btn_km = QPushButton("➕ Registrar Km Rodado")
        btn_km.setStyleSheet("background-color: #2563eb; color: white; font-weight: bold; padding: 10px;")
        btn_km.clicked.connect(self.add_km_record)
        tools.addWidget(btn_km)
        tools.addStretch()
        lay.addLayout(tools)

        self.table_km = QTableWidget(0, 6)
        self.table_km.setHorizontalHeaderLabels(
            ["Data", "Motorista", "Veículo", "Km Rodado", "Classificação", "Observação"]
        )
        self.table_km.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table_km)

        self.load_km_table()

    def setup_drivers_tab(self):
        lay = QVBoxLayout(self.tab_drivers)
        lay.setContentsMargins(10, 20, 10, 10)

        tools = QHBoxLayout()
        btn_add_driver = QPushButton("➕ Novo Motorista")
        btn_add_driver.setStyleSheet("background-color: #7c3aed; color: white; font-weight: bold; padding: 10px;")
        btn_add_driver.clicked.connect(self.add_driver)
        tools.addWidget(btn_add_driver)
        tools.addStretch()
        lay.addLayout(tools)

        self.table_drivers = QTableWidget(0, 4)
        self.table_drivers.setHorizontalHeaderLabels(["Motorista", "Categoria CNH", "Validade CNH", "Cursos"])
        self.table_drivers.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table_drivers)

        self.load_drivers_table()

    def setup_maintenance_tab(self):
        lay = QVBoxLayout(self.tab_maintenance)
        lay.setContentsMargins(10, 20, 10, 10)

        tools = QHBoxLayout()
        btn_sched = QPushButton("📅 Agendar Preventiva")
        btn_sched.setStyleSheet("background-color: #16a34a; color: white; font-weight: bold; padding: 10px;")
        btn_sched.clicked.connect(self.add_maintenance)
        btn_send_workshop = QPushButton("🏁 Aplicar Flags Oficina")
        btn_send_workshop.setStyleSheet("background-color: #b91c1c; color: white; font-weight: bold; padding: 10px;")
        btn_send_workshop.clicked.connect(self.apply_preventive_flags)
        tools.addWidget(btn_sched)
        tools.addWidget(btn_send_workshop)
        tools.addStretch()
        lay.addLayout(tools)

        self.table_maintenance = QTableWidget(0, 7)
        self.table_maintenance.setHorizontalHeaderLabels(
            ["Flag", "Veículo", "Tipo", "Data Prevista", "Km/Horímetro Alvo", "Status", "Responsável"]
        )
        self.table_maintenance.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table_maintenance)

        self.load_maintenance_table()

    def setup_fines_tab(self):
        lay = QVBoxLayout(self.tab_fines)
        lay.setContentsMargins(10, 20, 10, 10)

        tools = QHBoxLayout()
        btn_fine = QPushButton("📝 Registrar Multa")
        btn_fine.setStyleSheet("background-color: #dc2626; color: white; font-weight: bold; padding: 10px;")
        btn_fine.clicked.connect(self.add_fine)
        tools.addWidget(btn_fine)
        tools.addStretch()
        lay.addLayout(tools)

        self.table_fines = QTableWidget(0, 6)
        self.table_fines.setHorizontalHeaderLabels(
            ["Data", "Motorista", "Veículo", "Infração", "Valor", "Status"]
        )
        self.table_fines.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table_fines)

        self.load_fines_table()

    def load_fleet_table(self):
        self.table_fleet.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT code,tipo,modelo,placa,km,fleet_kind,status,operador FROM fleet_vehicles ORDER BY id DESC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_fleet_vehicle("FR-01", "Caminhão", "Volvo FH 540", "ABC-1234", "150.000 Km", "Própria", "🟢 Operante", "Carlos Silva")
            self.insert_fleet_vehicle("MQ-05", "Trator", "John Deere 7230J", "", "4.500 Hrs", "Própria", "🔴 Manutenção", "--")
            self.insert_fleet_vehicle("UT-02", "Utilitário", "Fiat Strada", "XYZ-9876", "45.000 Km", "Agregado", "🟢 Operante", "Equipe Campo")
            return self.load_fleet_table()
        for r in rows:
            self.add_fleet_row(*r)
        self.refresh_header_metrics()

    def load_drivers_table(self):
        self.table_drivers.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT nome,cnh_categoria,cnh_validade,cursos FROM fleet_drivers ORDER BY nome ASC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_driver("Carlos Silva", "D", "2028-11-30", "MOPP")
            return self.load_drivers_table()
        for nome, cat, validade, cursos in rows:
            r = self.table_drivers.rowCount()
            self.table_drivers.insertRow(r)
            self.table_drivers.setItem(r, 0, QTableWidgetItem(nome))
            self.table_drivers.setItem(r, 1, QTableWidgetItem(cat))
            self.table_drivers.setItem(r, 2, QTableWidgetItem(validade))
            self.table_drivers.setItem(r, 3, QTableWidgetItem(cursos))

    def load_fuel_table(self):
        self.table_fuel.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT data,veiculo,litros,total,posto FROM fleet_fuel ORDER BY id DESC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_fuel("14/02/2026", "Volvo FH 540", "450 L", "R$ 2.925,00", "Premium")
            return self.load_fuel_table()
        for r in rows:
            self.add_fuel_row(*r)
        self.reclassify_fuel_rows()
        self.refresh_header_metrics()

    def load_km_table(self):
        self.table_km.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT data,motorista,veiculo,km,classificacao,obs FROM fleet_km ORDER BY id DESC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_km("22/05/2026", "Carlos Silva", "Volvo FH 540", "320", "Premium", "Rota eficiente")
            self.insert_km("22/05/2026", "João Pereira", "Fiat Strada", "180", "Ofensor", "Consumo acima da meta")
            return self.load_km_table()
        for r in rows:
            self.add_km_row(*r)
        self.reclassify_km_rows()

    def load_maintenance_table(self):
        self.table_maintenance.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT veiculo,tipo,data_prev,alvo,status,resp FROM fleet_maintenance ORDER BY id DESC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_maintenance("Volvo FH 540", "Troca de óleo", "2026-06-01", "155.000 Km", "Pendente", "Oficina Interna")
            self.insert_maintenance("John Deere 7230J", "Revisão geral", "2026-06-10", "4.800 Hrs", "Programada", "Equipe Campo")
            return self.load_maintenance_table()
        for r in rows:
            self.add_maintenance_row(*r)
        self.refresh_header_metrics()

    def load_fines_table(self):
        self.table_fines.setRowCount(0)
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT data,motorista,veiculo,infracao,valor,status FROM fleet_fines ORDER BY id DESC")
        rows = cur.fetchall(); conn.close()
        if not rows:
            self.insert_fine("2026-05-18", "João Pereira", "Fiat Strada", "Excesso de velocidade", "R$ 195,23", "Em aberto")
            return self.load_fines_table()
        for r in rows:
            self.add_fine_row(*r)

    def insert_fleet_vehicle(self, code, tipo, modelo, placa, km, fleet_kind, status, operador):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_vehicles (code,tipo,modelo,placa,km,fleet_kind,status,operador) VALUES (?,?,?,?,?,?,?,?)",
            (code, tipo, modelo, placa, km, fleet_kind, status, operador),
        )
        conn.commit(); conn.close()

    def insert_driver(self, nome, categoria, validade, cursos):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_drivers (nome,cnh_categoria,cnh_validade,cursos) VALUES (?,?,?,?)",
            (nome, categoria, validade, cursos),
        )
        conn.commit(); conn.close()

    def insert_fuel(self, data, veiculo, litros, total, posto):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_fuel (data,veiculo,litros,total,posto) VALUES (?,?,?,?,?)",
            (data, veiculo, litros, total, posto),
        )
        conn.commit(); conn.close()

    def insert_km(self, data, motorista, veiculo, km, classificacao, obs):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_km (data,motorista,veiculo,km,classificacao,obs) VALUES (?,?,?,?,?,?)",
            (data, motorista, veiculo, km, classificacao, obs),
        )
        conn.commit(); conn.close()

    def insert_maintenance(self, veiculo, tipo, data_prev, alvo, status, resp):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_maintenance (veiculo,tipo,data_prev,alvo,status,resp) VALUES (?,?,?,?,?,?)",
            (veiculo, tipo, data_prev, alvo, status, resp),
        )
        conn.commit(); conn.close()

    def insert_fine(self, data, motorista, veiculo, infracao, valor, status):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute(
            "INSERT INTO fleet_fines (data,motorista,veiculo,infracao,valor,status) VALUES (?,?,?,?,?,?)",
            (data, motorista, veiculo, infracao, valor, status),
        )
        conn.commit(); conn.close()

    # --- Funções Auxiliares ---
    def add_fleet_row(self, id_cod, tipo, modelo, placa, km, fleet_kind, status, op):
        r = self.table_fleet.rowCount()
        self.table_fleet.insertRow(r)
        self.table_fleet.setItem(r, 0, QTableWidgetItem(id_cod))
        self.table_fleet.setItem(r, 1, QTableWidgetItem(tipo))
        self.table_fleet.setItem(r, 2, QTableWidgetItem(modelo))
        self.table_fleet.setItem(r, 3, QTableWidgetItem(placa or "-"))
        self.table_fleet.setItem(r, 4, QTableWidgetItem(km))
        self.table_fleet.setItem(r, 5, QTableWidgetItem(fleet_kind or "Própria"))
        
        item_status = QTableWidgetItem(status)
        if "Manutenção" in status:
            item_status.setForeground(QColor("red"))
            item_status.setFont(item_status.font()) # Bold se quiser
        else:
            item_status.setForeground(QColor("green"))
            
        self.table_fleet.setItem(r, 6, item_status)
        self.table_fleet.setItem(r, 7, QTableWidgetItem(op))

    def add_fuel_row(self, data, veiculo, litros, total, posto):
        r = self.table_fuel.rowCount()
        self.table_fuel.insertRow(r)
        self.table_fuel.setItem(r, 0, QTableWidgetItem(data))
        self.table_fuel.setItem(r, 1, QTableWidgetItem(veiculo))
        self.table_fuel.setItem(r, 2, QTableWidgetItem(litros))
        self.table_fuel.setItem(r, 3, QTableWidgetItem(total))
        self.table_fuel.setItem(r, 4, QTableWidgetItem(posto))

    def add_km_row(self, data, motorista, veiculo, km, classificacao, obs):
        r = self.table_km.rowCount()
        self.table_km.insertRow(r)
        self.table_km.setItem(r, 0, QTableWidgetItem(data))
        self.table_km.setItem(r, 1, QTableWidgetItem(motorista))
        self.table_km.setItem(r, 2, QTableWidgetItem(veiculo))
        self.table_km.setItem(r, 3, QTableWidgetItem(str(km)))
        cls_item = QTableWidgetItem(classificacao)
        cls_item.setForeground(QColor("#16a34a" if classificacao == "Premium" else "#dc2626"))
        self.table_km.setItem(r, 4, cls_item)
        self.table_km.setItem(r, 5, QTableWidgetItem(obs))

    def reclassify_km_rows(self):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT id, km FROM fleet_km")
        rows = cur.fetchall()
        if not rows:
            conn.close()
            return
        kms = [self._parse_float(r[1], 0.0) for r in rows]
        avg_km = sum(kms) / len(kms) if kms else 0.0
        for row_id, km_txt in rows:
            km_val = self._parse_float(km_txt, 0.0)
            cls = "Premium" if km_val >= avg_km else "Ofensor"
            cur.execute("UPDATE fleet_km SET classificacao=? WHERE id=?", (cls, row_id))
        conn.commit()
        conn.close()

    def reclassify_fuel_rows(self):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT id, litros, total FROM fleet_fuel")
        rows = cur.fetchall()
        if not rows:
            conn.close()
            return
        prices = []
        by_id_price = {}
        for row_id, litros_txt, total_txt in rows:
            litros = self._parse_float(litros_txt, 0.0)
            total = self._parse_float(total_txt, 0.0)
            price = (total / litros) if litros > 0 else 0.0
            prices.append(price)
            by_id_price[row_id] = price
        avg_price = sum(prices) / len(prices) if prices else 0.0
        for row_id, price in by_id_price.items():
            # Menor preço = Premium | Maior preço = Ofensor
            posto_cls = "Premium" if price <= avg_price else "Ofensor"
            cur.execute("UPDATE fleet_fuel SET posto=? WHERE id=?", (posto_cls, row_id))
        conn.commit()
        conn.close()

    def add_maintenance_row(self, veiculo, tipo, data_prev, alvo, status, resp):
        r = self.table_maintenance.rowCount()
        self.table_maintenance.insertRow(r)
        flag_item = QTableWidgetItem()
        flag_item.setFlags(flag_item.flags() | Qt.ItemIsUserCheckable)
        flag_item.setCheckState(Qt.Unchecked)
        self.table_maintenance.setItem(r, 0, flag_item)
        self.table_maintenance.setItem(r, 1, QTableWidgetItem(veiculo))
        self.table_maintenance.setItem(r, 2, QTableWidgetItem(tipo))
        self.table_maintenance.setItem(r, 3, QTableWidgetItem(data_prev))
        self.table_maintenance.setItem(r, 4, QTableWidgetItem(alvo))
        self.table_maintenance.setItem(r, 5, QTableWidgetItem(status))
        self.table_maintenance.setItem(r, 6, QTableWidgetItem(resp))

    def add_fine_row(self, data, motorista, veiculo, infracao, valor, status):
        r = self.table_fines.rowCount()
        self.table_fines.insertRow(r)
        self.table_fines.setItem(r, 0, QTableWidgetItem(data))
        self.table_fines.setItem(r, 1, QTableWidgetItem(motorista))
        self.table_fines.setItem(r, 2, QTableWidgetItem(veiculo))
        self.table_fines.setItem(r, 3, QTableWidgetItem(infracao))
        self.table_fines.setItem(r, 4, QTableWidgetItem(valor))
        st_item = QTableWidgetItem(status)
        st_item.setForeground(QColor("#dc2626" if "aberto" in status.lower() else "#16a34a"))
        self.table_fines.setItem(r, 5, st_item)

    # --- Ações dos Botões ---
    def add_vehicle(self):
        tipo, ok = QInputDialog.getItem(self, "Novo Cadastro", "Tipo de Equipamento:", ["Caminhão", "Trator", "Carro", "Empilhadeira"], 0, False)
        if ok and tipo:
            modelo, ok2 = QInputDialog.getText(self, "Novo Cadastro", f"Modelo do {tipo}:")
            if ok2 and modelo:
                placa, ok3 = QInputDialog.getText(self, "Novo Cadastro", "Placa (opcional):")
                if not ok3:
                    return
                km_inicial, ok_km = QInputDialog.getText(self, "Novo Cadastro", "KM inicial:")
                if not ok_km:
                    return
                fleet_kind, ok_fk = QInputDialog.getItem(
                    self,
                    "Novo Cadastro",
                    "Tipo de frota:",
                    ["Própria", "Agregado"],
                    0,
                    False,
                )
                if not ok_fk:
                    return
                drivers = self.get_driver_names()
                if not drivers:
                    QMessageBox.warning(self, "Cadastro", "Cadastre um motorista antes de cadastrar veículo.")
                    return
                operador, ok4 = QInputDialog.getItem(self, "Novo Cadastro", "Motorista responsável:", drivers, 0, False)
                if not ok4 or not operador:
                    return

                cnh_cat = self.get_driver_category(operador)
                cnh_cat = (cnh_cat or "").strip().upper()
                if tipo == "Caminhão" and cnh_cat not in {"D", "E"}:
                    QMessageBox.warning(self, "CNH inválida", "Para Caminhão, o motorista precisa categoria D ou E.")
                    return
                if tipo == "Trator" and cnh_cat not in {"C", "D", "E"}:
                    QMessageBox.warning(self, "CNH inválida", "Para Trator, o motorista precisa categoria C, D ou E.")
                    return
                code = f"NV-{self.table_fleet.rowCount()+1}"
                km_val = self._parse_float(km_inicial, 0.0)
                km_txt = f"{km_val:.0f} Km"
                self.insert_fleet_vehicle(code, tipo, modelo, placa.strip().upper(), km_txt, fleet_kind, "🟢 Operante", operador)
                self.load_fleet_table()
                QMessageBox.information(self, "Sucesso", "Equipamento adicionado à frota!")

    def add_driver(self):
        nome, ok = QInputDialog.getText(self, "Novo Motorista", "Nome do motorista:")
        if not ok or not nome.strip():
            return
        categoria, ok = QInputDialog.getText(self, "Novo Motorista", "Categoria CNH (ex: B, C, D, E):")
        if not ok:
            return
        validade, ok = QInputDialog.getText(self, "Novo Motorista", "Validade CNH (YYYY-MM-DD):")
        if not ok:
            return
        cursos, ok = QInputDialog.getText(self, "Novo Motorista", "Cursos (ex: MOPP, NR20):")
        if not ok:
            return
        self.insert_driver(nome.strip(), categoria.strip().upper(), validade.strip(), cursos.strip())
        self.load_drivers_table()
        QMessageBox.information(self, "Motoristas", "Motorista cadastrado com sucesso.")

    def get_driver_names(self):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT nome FROM fleet_drivers ORDER BY nome ASC")
        names = [r[0] for r in cur.fetchall()]
        conn.close()
        return names

    def send_maintenance(self):
        row = self.table_fleet.currentRow()
        if row >= 0:
            id_maq = self.table_fleet.item(row, 0).text()
            self.table_fleet.item(row, 5).setText("🔴 Manutenção")
            self.table_fleet.item(row, 5).setForeground(QColor("red"))
            self.update_vehicle_status(id_maq, "🔴 Manutenção")
            QMessageBox.warning(self, "Manutenção", f"Veículo {id_maq} enviado para a oficina interna.")
        else:
            QMessageBox.warning(self, "Erro", "Selecione um veículo na tabela primeiro.")

    def return_operational(self):
        row = self.table_fleet.currentRow()
        if row >= 0:
            id_maq = self.table_fleet.item(row, 0).text()
            self.table_fleet.item(row, 5).setText("🟢 Operante")
            self.table_fleet.item(row, 5).setForeground(QColor("green"))
            self.update_vehicle_status(id_maq, "🟢 Operante")
            QMessageBox.information(self, "Frota", f"Veículo {id_maq} retornou para Operante.")
        else:
            QMessageBox.warning(self, "Erro", "Selecione um veículo na tabela primeiro.")

    def update_vehicle_status(self, code: str, status: str):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("UPDATE fleet_vehicles SET status=? WHERE code=?", (status, code))
        conn.commit()
        conn.close()
        self.refresh_header_metrics()

    def refresh_header_metrics(self):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM fleet_vehicles WHERE status LIKE '%Manutenção%'")
        maintenance_count = int(cur.fetchone()[0] or 0)

        cur.execute("SELECT litros FROM fleet_fuel")
        liters_rows = cur.fetchall()
        conn.close()

        total_liters = 0.0
        for (litros_txt,) in liters_rows:
            total_liters += self._parse_float(litros_txt, 0.0)

        self.lbl_maint_count.setText(f"🔧 Em Manutenção: <b>{maintenance_count} Unidades</b>")
        self.lbl_fuel_month.setText(f"🔥 Combustível (Mês): <b>{total_liters:,.0f} L</b>")

    def apply_preventive_flags(self):
        flagged_vehicles = []
        for row in range(self.table_maintenance.rowCount()):
            flag_item = self.table_maintenance.item(row, 0)
            if flag_item and flag_item.checkState() == Qt.Checked:
                veiculo_item = self.table_maintenance.item(row, 1)
                if veiculo_item:
                    flagged_vehicles.append(veiculo_item.text().strip())
        if not flagged_vehicles:
            QMessageBox.information(self, "Preventiva", "Nenhum veículo flagado.")
            return
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        for veiculo in flagged_vehicles:
            cur.execute("UPDATE fleet_maintenance SET status='Em oficina' WHERE veiculo=?", (veiculo,))
            cur.execute("UPDATE fleet_vehicles SET status='🔴 Manutenção' WHERE modelo LIKE ?", (f"%{veiculo}%",))
        conn.commit()
        conn.close()

        self.load_maintenance_table()
        self.load_fleet_table()
        QMessageBox.information(self, "Preventiva", f"{len(flagged_vehicles)} veículo(s) enviado(s) para oficina.")

    def add_fuel(self):
        vehicles = self.get_vehicle_names()
        if not vehicles:
            QMessageBox.warning(self, "Abastecimento", "Não há veículos cadastrados.")
            return
        veiculo, ok = QInputDialog.getItem(self, "Abastecimento", "Veículo:", vehicles, 0, False)
        if not ok or not veiculo:
            return
        litros_txt, ok = QInputDialog.getText(self, "Abastecimento", "Litros:")
        if not ok:
            return
        total_txt, ok = QInputDialog.getText(self, "Abastecimento", "Valor total (R$):")
        if not ok:
            return
        litros = self._parse_float(litros_txt, 0.0)
        total = self._parse_float(total_txt, 0.0)
        if litros <= 0 or total < 0:
            QMessageBox.warning(self, "Dados inválidos", "Informe litros e valor total válidos.")
            return
        self.insert_fuel("22/05/2026", veiculo.strip(), f"{litros:.2f} L", f"R$ {total:,.2f}", "Pendente")
        self.reclassify_fuel_rows()
        self.load_fuel_table()
        QMessageBox.information(self, "Abastecimento", "Lançamento salvo com classificação automática por preço.")

    def get_vehicle_names(self):
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT modelo, placa FROM fleet_vehicles ORDER BY modelo ASC")
        rows = cur.fetchall()
        conn.close()
        names = []
        for modelo, placa in rows:
            label = modelo if not placa else f"{modelo} ({placa})"
            names.append(label)
        return names

    def get_driver_category(self, nome: str) -> str:
        conn = sqlite3.connect(self.db_path); cur = conn.cursor()
        cur.execute("SELECT cnh_categoria FROM fleet_drivers WHERE nome=? LIMIT 1", (nome,))
        row = cur.fetchone()
        conn.close()
        return row[0] if row else ""

    def add_km_record(self):
        drivers = self.get_driver_names()
        if not drivers:
            QMessageBox.warning(
                self,
                "Km Rodado",
                "Não há motoristas cadastrados.\nCadastre um motorista antes de lançar KM.",
            )
            return

        motorista, ok = QInputDialog.getItem(
            self,
            "Km Rodado",
            "Motorista cadastrado:",
            drivers,
            0,
            False,
        )
        if not ok or not motorista:
            return

        vehicles = self.get_vehicle_names()
        if not vehicles:
            QMessageBox.warning(self, "Km Rodado", "Não há veículos cadastrados.")
            return
        veiculo, ok2 = QInputDialog.getItem(self, "Km Rodado", "Veículo:", vehicles, 0, False)
        if not ok2 or not veiculo:
            return
        km_txt, ok3 = QInputDialog.getText(self, "Km Rodado", "Km rodado:")
        if not ok3:
            return
        km_val = self._parse_float(km_txt, 0.0)
        if km_val <= 0:
            QMessageBox.warning(self, "Dados inválidos", "Informe um km rodado válido.")
            return
        self.insert_km("22/05/2026", motorista, veiculo, f"{km_val:.0f}", "Pendente", "Novo lançamento")
        self.reclassify_km_rows()
        self.load_km_table()

    def add_maintenance(self):
        vehicles = self.get_vehicle_names()
        if not vehicles:
            QMessageBox.warning(self, "Preventiva", "Não há veículos cadastrados.")
            return
        veiculo, ok = QInputDialog.getItem(self, "Preventiva", "Veículo:", vehicles, 0, False)
        if ok and veiculo:
            self.insert_maintenance(veiculo, "Revisão", "2026-06-15", "0 Km", "Programada", "Oficina")
            self.load_maintenance_table()

    def add_fine(self):
        drivers = self.get_driver_names()
        vehicles = self.get_vehicle_names()
        if not drivers:
            QMessageBox.warning(self, "Multa", "Não há motoristas cadastrados.")
            return
        if not vehicles:
            QMessageBox.warning(self, "Multa", "Não há veículos cadastrados.")
            return
        motorista, ok = QInputDialog.getItem(self, "Multa", "Motorista:", drivers, 0, False)
        if not ok or not motorista:
            return
        veiculo, okv = QInputDialog.getItem(self, "Multa", "Veículo:", vehicles, 0, False)
        if not okv or not veiculo:
            return
        self.insert_fine("2026-05-22", motorista, veiculo, "Infração a definir", "R$ 0,00", "Em aberto")
        self.load_fines_table()
