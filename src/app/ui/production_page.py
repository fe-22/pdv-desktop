from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame, QGridLayout, QTableWidget,
    QTableWidgetItem, QHeaderView, QPushButton, QHBoxLayout, QScrollArea,
    QMessageBox, QDialog, QFormLayout, QLineEdit, QComboBox, QDialogButtonBox
)
from PySide6.QtCore import Qt
from collections import defaultdict


class ProductionPage(QWidget):
    def __init__(self, bus=None):
        super().__init__()
        self.bus = bus
        self.vehicle_km_map = {}
        self.init_ui()

    def init_ui(self):
        self.setStyleSheet("background-color: #121417; color: #e5e7eb;")
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(10)

        header = QLabel("FROTA - CONTROLE OPERACIONAL")
        header.setStyleSheet("font-size: 20px; font-weight: bold; color: #22c55e;")
        layout.addWidget(header)

        action_row = QHBoxLayout()
        btn_vehicle = self.make_action_button("Cadastrar Veículo")
        btn_vehicle.clicked.connect(self.open_vehicle_dialog)
        action_row.addWidget(btn_vehicle)

        btn_driver = self.make_action_button("Cadastrar Motorista")
        btn_driver.clicked.connect(self.open_driver_dialog)
        action_row.addWidget(btn_driver)

        btn_event = self.make_action_button("Cadastrar Evento")
        btn_event.clicked.connect(self.open_event_dialog)
        action_row.addWidget(btn_event)

        btn_refuel = self.make_action_button("Cadastrar Abastecimento")
        btn_refuel.clicked.connect(self.open_refuel_dialog)
        action_row.addWidget(btn_refuel)
        action_row.addStretch()
        layout.addLayout(action_row)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)
        kpi_grid.addWidget(self.make_kpi_card("Veículos Ativos", "18", "#2563eb"), 0, 0)
        kpi_grid.addWidget(self.make_kpi_card("Manutenção Vencendo (7 dias)", "4", "#f59e0b"), 0, 1)
        kpi_grid.addWidget(self.make_kpi_card("Consumo Médio (km/l)", "8.7", "#10b981"), 1, 0)
        kpi_grid.addWidget(self.make_kpi_card("Multas no Mês", "3", "#ef4444"), 1, 1)
        layout.addLayout(kpi_grid)

        fuel_kpi_grid = QGridLayout()
        fuel_kpi_grid.setSpacing(8)
        fuel_kpi_grid.addWidget(self.make_kpi_card("Preço Médio Diesel S10", "R$ 6,29/L", "#0ea5e9"), 0, 0)
        fuel_kpi_grid.addWidget(self.make_kpi_card("Preço Médio Gasolina", "R$ 5,89/L", "#f97316"), 0, 1)
        fuel_kpi_grid.addWidget(self.make_kpi_card("Preço Médio Etanol", "R$ 4,19/L", "#84cc16"), 1, 0)
        fuel_kpi_grid.addWidget(self.make_kpi_card("Custo Médio por Km", "R$ 0,73/km", "#a855f7"), 1, 1)
        layout.addLayout(fuel_kpi_grid)

        driver_grid = QGridLayout()
        driver_grid.setSpacing(8)
        self.card_premium_value = QLabel("-")
        self.card_offender_value = QLabel("-")
        self.card_best_station_value = QLabel("-")
        driver_grid.addWidget(
            self.make_driver_highlight_card("Motorista Premium", self.card_premium_value, "#22c55e"), 0, 0
        )
        driver_grid.addWidget(
            self.make_driver_highlight_card("Motorista Ofensor", self.card_offender_value, "#ef4444"), 0, 1
        )
        driver_grid.addWidget(
            self.make_driver_highlight_card("Melhor Posto (Custo/Km)", self.card_best_station_value, "#0ea5e9"), 1, 0, 1, 2
        )
        layout.addLayout(driver_grid)

        layout.addWidget(self.make_driver_table())
        layout.addWidget(self.make_maintenance_table())
        layout.addWidget(self.make_fuel_table())
        layout.addWidget(self.make_refuel_recommendation_table())
        layout.addWidget(self.make_fines_table())

        btn_export = QPushButton("Exportar Controle de Frota")
        btn_export.setCursor(Qt.PointingHandCursor)
        btn_export.setStyleSheet(
            "background-color: #1f2937; color: white; font-weight: bold; "
            "border: 1px solid #374151; border-radius: 6px; padding: 10px;"
        )
        layout.addWidget(btn_export)
        layout.addStretch()

        scroll.setWidget(content)
        root_layout.addWidget(scroll)
        self.bootstrap_vehicle_km_map()
        self.refresh_refuel_recommendations()
        self.refresh_dashboard_indicators()

    def make_action_button(self, text):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            "background-color: #0f766e; color: white; font-weight: bold; "
            "border: 1px solid #115e59; border-radius: 6px; padding: 8px 12px;"
        )
        return btn

    def make_kpi_card(self, title, value, color):
        frame = QFrame()
        frame.setMinimumHeight(92)
        frame.setStyleSheet(
            f"background-color: #1f2937; border-left: 5px solid {color}; "
            "border-radius: 6px; padding: 8px;"
        )
        lay = QVBoxLayout(frame)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("font-size: 12px; color: #9ca3af;")
        lbl_value = QLabel(value)
        lbl_value.setStyleSheet("font-size: 28px; font-weight: bold; color: #f9fafb;")
        lay.addWidget(lbl_title)
        lay.addWidget(lbl_value)
        return frame

    def make_driver_highlight_card(self, title, value_label, color):
        frame = QFrame()
        frame.setMinimumHeight(88)
        frame.setStyleSheet(
            f"background-color: #1f2937; border-left: 5px solid {color}; "
            "border-radius: 6px; padding: 8px;"
        )
        lay = QVBoxLayout(frame)
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("font-size: 12px; color: #d1d5db; font-weight: 600;")
        lbl_value = value_label
        lbl_value.setWordWrap(True)
        lbl_value.setStyleSheet("font-size: 16px; font-weight: bold; color: #f9fafb;")
        lay.addWidget(lbl_title)
        lay.addWidget(lbl_value)
        return frame

    def make_driver_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Resumo por Motorista"))
        table = QTableWidget(4, 6)
        self.driver_table = table
        table.setMinimumHeight(180)
        table.setHorizontalHeaderLabels(
            ["Motorista", "Veículo Principal", "Km Rodado", "Consumo Médio", "Multas", "Status"]
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        rows = [
            ("Ana Teixeira", "Utilitário 02", "980 km", "10.21 km/l", "0", "Premium"),
            ("Bruno Lima", "Van 03", "1.720 km", "9.45 km/l", "1", "Regular"),
            ("Paulo Neri", "Carreta 07", "4.010 km", "7.71 km/l", "1", "Atenção"),
            ("Carlos Souza", "Caminhão 01", "3.350 km", "8.17 km/l", "2", "Ofensor"),
        ]
        self.fill_rows(table, rows)
        lay.addWidget(table)
        return frame

    def make_maintenance_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Manutenção Preventiva"))
        table = QTableWidget(4, 5)
        self.maintenance_table = table
        table.setMinimumHeight(180)
        table.setHorizontalHeaderLabels(["Veículo", "Placa", "Serviço", "Vencimento", "Status"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        rows = [
            ("Caminhão 01", "ABC1D23", "Troca de óleo", "2026-05-26", "Agendar"),
            ("Van 03", "QWE4R56", "Revisão freio", "2026-05-24", "Urgente"),
            ("Carreta 07", "ZXC7V89", "Pneus", "2026-06-02", "Planejado"),
            ("Utilitário 02", "HJK8L10", "Alinhamento", "2026-05-30", "Planejado"),
        ]
        self.fill_rows(table, rows)
        lay.addWidget(table)
        return frame

    def make_fuel_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Consumo de Combustível"))
        table = QTableWidget(4, 10)
        self.fuel_table = table
        table.setMinimumHeight(180)
        table.setHorizontalHeaderLabels(
            [
                "Data", "Veículo", "Motorista", "Posto/Local", "Combustível",
                "Preço/Litro", "Litros", "Km Início", "Km Final", "Km/L"
            ]
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        rows = [
            ("2026-05-05", "Caminhão 01", "Carlos Souza", "Posto BR - Centro", "Diesel S10", "R$ 6,25", "410", "152300", "155650", "8.17"),
            ("2026-05-10", "Van 03", "Bruno Lima", "Posto Shell - Norte", "Gasolina", "R$ 5,92", "182", "88320", "90040", "9.45"),
            ("2026-05-14", "Carreta 07", "Paulo Neri", "Posto Ipiranga - Rodovia", "Diesel S10", "R$ 6,33", "520", "324500", "328510", "7.71"),
            ("2026-05-20", "Utilitário 02", "Ana Teixeira", "Posto BR - Sul", "Etanol", "R$ 4,18", "96", "45110", "46090", "10.21"),
        ]
        self.fill_rows(table, rows)
        lay.addWidget(table)
        return frame

    def make_fines_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        lay.addWidget(QLabel("Multas por Motorista"))
        table = QTableWidget(3, 6)
        self.fines_table = table
        table.setMinimumHeight(165)
        table.setHorizontalHeaderLabels(["Data", "Motorista", "Veículo", "Infração", "Valor", "Situação"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        rows = [
            ("2026-05-06", "Carlos Souza", "Caminhão 01", "Excesso de velocidade", "R$ 195,23", "Pendente"),
            ("2026-05-12", "Paulo Neri", "Carreta 07", "Estacionamento irregular", "R$ 130,16", "Recorrida"),
            ("2026-05-19", "Bruno Lima", "Van 03", "Avanço de sinal", "R$ 293,47", "Paga"),
        ]
        self.fill_rows(table, rows)
        lay.addWidget(table)
        return frame

    def make_refuel_recommendation_table(self):
        frame = QFrame()
        frame.setStyleSheet("background-color: #1f2937; border-radius: 6px;")
        lay = QVBoxLayout(frame)
        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("Recomendação de Abastecimento por Motorista (Km/L x Preço)"))
        btn_refresh = QPushButton("Atualizar Recomendações")
        btn_refresh.setCursor(Qt.PointingHandCursor)
        btn_refresh.setStyleSheet(
            "background-color: #334155; color: white; font-weight: 600; "
            "border: 1px solid #475569; border-radius: 6px; padding: 6px 10px;"
        )
        btn_refresh.clicked.connect(self.refresh_refuel_recommendations)
        title_row.addStretch()
        title_row.addWidget(btn_refresh)
        lay.addLayout(title_row)

        table = QTableWidget(0, 5)
        self.recommendation_table = table
        table.setMinimumHeight(150)
        table.setHorizontalHeaderLabels(
            ["Motorista", "Posto Recomendado", "Combustível", "Custo Estimado/Km", "Economia vs Média"]
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(table)
        return frame

    @staticmethod
    def fill_rows(table, rows):
        for row_idx, row in enumerate(rows):
            for col_idx, val in enumerate(row):
                table.setItem(row_idx, col_idx, QTableWidgetItem(str(val)))

    def open_vehicle_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Cadastrar Veículo")
        form = QFormLayout(dialog)

        inp_vehicle = QLineEdit()
        inp_plate = QLineEdit()
        inp_driver = QComboBox()
        inp_driver.setEditable(True)
        inp_driver.addItem("")
        inp_driver.addItems(self.get_driver_names())
        inp_km = QLineEdit()
        inp_status = QComboBox()
        inp_status.addItems(["Ativo", "Manutenção", "Inativo"])

        form.addRow("Veículo:", inp_vehicle)
        form.addRow("Placa:", inp_plate)
        form.addRow("Motorista:", inp_driver)
        form.addRow("Km Atual:", inp_km)
        form.addRow("Status:", inp_status)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        if not inp_vehicle.text().strip() or not inp_plate.text().strip():
            QMessageBox.warning(self, "Dados obrigatórios", "Informe pelo menos Veículo e Placa.")
            return

        self.append_row(
            self.driver_table,
            [
                inp_driver.currentText().strip() or "Não informado",
                inp_vehicle.text().strip(),
                "-",
                "-",
                "0",
                inp_status.currentText(),
            ],
        )
        km_num = self.parse_float(inp_km.text().strip())
        if km_num is not None:
            self.vehicle_km_map[inp_vehicle.text().strip()] = km_num

    def open_driver_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Cadastrar Motorista")
        form = QFormLayout(dialog)

        inp_name = QLineEdit()
        inp_vehicle = QComboBox()
        inp_vehicle.setEditable(True)
        inp_vehicle.addItem("")
        inp_vehicle.addItems(self.get_vehicle_names())
        inp_km = QLineEdit()
        inp_consumption = QLineEdit()
        inp_cnh = QLineEdit()
        inp_category = QComboBox()
        inp_category.addItems(["A", "B", "C", "D", "E", "AB", "AC", "AD", "AE"])
        inp_validity = QLineEdit()
        inp_validity.setPlaceholderText("YYYY-MM-DD")
        inp_courses = QLineEdit()
        inp_courses.setPlaceholderText("Ex.: MOPP, Direção defensiva")
        inp_status = QComboBox()
        inp_status.addItems(["Premium", "Regular", "Atenção", "Ofensor"])

        form.addRow("Motorista:", inp_name)
        form.addRow("Veículo principal:", inp_vehicle)
        form.addRow("Km Rodado:", inp_km)
        form.addRow("Consumo médio (km/l):", inp_consumption)
        form.addRow("CNH número:", inp_cnh)
        form.addRow("Categoria CNH:", inp_category)
        form.addRow("Validade CNH:", inp_validity)
        form.addRow("Cursos:", inp_courses)
        form.addRow("Status:", inp_status)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        if not inp_name.text().strip():
            QMessageBox.warning(self, "Dados obrigatórios", "Informe o nome do motorista.")
            return

        self.append_row(
            self.driver_table,
            [
                inp_name.text().strip(),
                inp_vehicle.currentText().strip() or "-",
                f"{inp_km.text().strip() or '-'} km",
                f"{inp_consumption.text().strip() or '-'} km/l",
                "0",
                inp_status.currentText(),
            ],
        )
        QMessageBox.information(
            self,
            "Motorista cadastrado",
            (
                f"Motorista: {inp_name.text().strip()}\n"
                f"CNH: {inp_cnh.text().strip() or '-'} | Categoria: {inp_category.currentText()}\n"
                f"Validade: {inp_validity.text().strip() or '-'}\n"
                f"Cursos: {inp_courses.text().strip() or '-'}"
            ),
        )

    def open_event_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Cadastrar Evento")
        form = QFormLayout(dialog)

        inp_type = QComboBox()
        inp_type.addItems(["Multa", "Manutenção"])
        inp_date = QLineEdit()
        inp_date.setPlaceholderText("YYYY-MM-DD")
        inp_vehicle = QComboBox()
        inp_vehicle.setEditable(True)
        inp_vehicle.addItem("")
        inp_vehicle.addItems(self.get_vehicle_names())
        inp_driver = QComboBox()
        inp_driver.setEditable(True)
        inp_driver.addItem("")
        inp_driver.addItems(self.get_driver_names())
        inp_detail_1 = QLineEdit()
        inp_detail_2 = QLineEdit()
        inp_detail_3 = QLineEdit()
        inp_detail_1.setPlaceholderText("Multa: Infração | Manutenção: Placa | Abastecimento: Posto/Local")
        inp_detail_2.setPlaceholderText("Multa: Valor | Manutenção: Serviço | Abastecimento: Combustível")
        inp_detail_3.setPlaceholderText("Multa: Situação | Manutenção: Status | Abastecimento: Preço/Litro")
        

        form.addRow("Tipo:", inp_type)
        form.addRow("Data:", inp_date)
        form.addRow("Veículo:", inp_vehicle)
        form.addRow("Motorista:", inp_driver)
        form.addRow("Detalhe 1:", inp_detail_1)
        form.addRow("Detalhe 2:", inp_detail_2)
        form.addRow("Detalhe 3:", inp_detail_3)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        event_type = inp_type.currentText()
        date_val = inp_date.text().strip() or "-"
        vehicle_val = inp_vehicle.currentText().strip() or "-"
        driver_val = inp_driver.currentText().strip() or "-"
        d1 = inp_detail_1.text().strip() or "-"
        d2 = inp_detail_2.text().strip() or "-"
        d3 = inp_detail_3.text().strip() or "-"

        if event_type == "Multa":
            self.append_row(self.fines_table, [date_val, driver_val, vehicle_val, d1, d2, d3])
        else:
            self.append_row(self.maintenance_table, [vehicle_val, d1, d2, date_val, d3])
        self.refresh_dashboard_indicators()

    def open_refuel_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Cadastrar Abastecimento")
        form = QFormLayout(dialog)

        inp_date = QLineEdit()
        inp_date.setPlaceholderText("YYYY-MM-DD")
        inp_vehicle = QComboBox()
        inp_vehicle.setEditable(True)
        inp_vehicle.addItem("")
        inp_vehicle.addItems(self.get_vehicle_names())
        inp_driver = QComboBox()
        inp_driver.setEditable(True)
        inp_driver.addItem("")
        inp_driver.addItems(self.get_driver_names())
        inp_station = QLineEdit()
        inp_product = QComboBox()
        inp_product.setEditable(True)
        inp_product.addItems(["Diesel S10", "Diesel S500", "Gasolina", "Etanol", "GNV"])
        inp_price = QLineEdit()
        inp_price.setPlaceholderText("Ex.: 6,29")
        inp_liters = QLineEdit()
        inp_km_start = QLineEdit()
        inp_km_start.setReadOnly(True)
        inp_km_end = QLineEdit()

        form.addRow("Data:", inp_date)
        form.addRow("Estabelecimento (Posto):", inp_station)
        form.addRow("Produto (Combustível):", inp_product)
        form.addRow("Veículo:", inp_vehicle)
        form.addRow("Motorista:", inp_driver)
        form.addRow("Preço por litro:", inp_price)
        form.addRow("Litros:", inp_liters)
        form.addRow("Km início:", inp_km_start)
        form.addRow("Km atual (final):", inp_km_end)

        def update_km_start():
            v = inp_vehicle.currentText().strip()
            km_base = self.vehicle_km_map.get(v)
            inp_km_start.setText(str(int(km_base)) if km_base is not None else "")

        inp_vehicle.currentTextChanged.connect(update_km_start)
        update_km_start()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        date_val = inp_date.text().strip() or "-"
        station_val = inp_station.text().strip() or "-"
        product_val = inp_product.currentText().strip() or "-"
        vehicle_val = inp_vehicle.currentText().strip() or "-"
        driver_val = inp_driver.currentText().strip() or "-"
        price_val = inp_price.text().strip()
        liters_val = inp_liters.text().strip() or "-"
        km_start_val = inp_km_start.text().strip() or "-"
        km_end_val = inp_km_end.text().strip() or "-"

        if not station_val or station_val == "-" or not product_val or product_val == "-":
            QMessageBox.warning(self, "Dados obrigatórios", "Informe posto e produto do abastecimento.")
            return

        km_l = "-"
        km_start_num = self.parse_float(km_start_val)
        km_end_num = self.parse_float(km_end_val)
        liters_num = self.parse_float(liters_val)
        if km_start_num is not None and km_end_num is not None and liters_num and liters_num > 0:
            km_l = f"{(km_end_num - km_start_num) / liters_num:.2f}"

        if price_val:
            price_val = f"R$ {price_val}"
        else:
            price_val = "-"

        self.append_row(
            self.fuel_table,
            [date_val, vehicle_val, driver_val, station_val, product_val, price_val, liters_val, km_start_val, km_end_val, km_l],
        )
        if vehicle_val and vehicle_val != "-" and km_end_num is not None:
            self.vehicle_km_map[vehicle_val] = km_end_num
        self.refresh_refuel_recommendations()
        self.refresh_dashboard_indicators()

    @staticmethod
    def append_row(table, values):
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            table.setItem(row, col, QTableWidgetItem(str(value)))

    @staticmethod
    def parse_float(value):
        txt = str(value or "").strip()
        if not txt:
            return None
        txt = txt.replace("R$", "").replace("km/l", "").replace("km", "").replace(" ", "")
        txt = txt.replace(".", "").replace(",", ".") if "," in txt and txt.count(".") > 1 else txt.replace(",", ".")
        try:
            return float(txt)
        except ValueError:
            return None

    def get_driver_names(self):
        names = []
        for row in range(self.driver_table.rowCount()):
            item = self.driver_table.item(row, 0)
            if item and item.text().strip():
                names.append(item.text().strip())
        return sorted(set(names))

    def get_vehicle_names(self):
        names = []
        for row in range(self.driver_table.rowCount()):
            item = self.driver_table.item(row, 1)
            if item and item.text().strip():
                names.append(item.text().strip())
        for row in range(self.maintenance_table.rowCount()):
            item = self.maintenance_table.item(row, 0)
            if item and item.text().strip():
                names.append(item.text().strip())
        return sorted(set(names))

    def refresh_refuel_recommendations(self):
        # custo por km = preco_litro / (km/l)
        grouped = defaultdict(list)
        driver_avg = defaultdict(list)
        for row in range(self.fuel_table.rowCount()):
            driver_item = self.fuel_table.item(row, 2)
            posto_item = self.fuel_table.item(row, 3)
            comb_item = self.fuel_table.item(row, 4)
            preco_item = self.fuel_table.item(row, 5)
            km_l_item = self.fuel_table.item(row, 9)
            if not all([driver_item, posto_item, comb_item, preco_item, km_l_item]):
                continue
            driver = driver_item.text().strip()
            posto = posto_item.text().strip()
            comb = comb_item.text().strip()
            preco_litro = self.parse_float(preco_item.text())
            km_l = self.parse_float(km_l_item.text())
            if not driver or not posto or not comb or not preco_litro or not km_l or km_l <= 0:
                continue
            cost_km = preco_litro / km_l
            grouped[driver].append((posto, comb, cost_km))
            driver_avg[driver].append(cost_km)

        self.recommendation_table.setRowCount(0)
        for driver, rows in grouped.items():
            best_posto, best_comb, best_cost = min(rows, key=lambda x: x[2])
            avg_cost = sum(driver_avg[driver]) / len(driver_avg[driver])
            savings = max(0.0, avg_cost - best_cost)
            self.append_row(
                self.recommendation_table,
                [
                    driver,
                    best_posto,
                    best_comb,
                    f"R$ {best_cost:.2f}/km",
                    f"R$ {savings:.2f}/km",
                ],
            )
        # Atualiza card do melhor posto
        if self.recommendation_table.rowCount() > 0:
            best_row = 0
            best_cost = float("inf")
            for row in range(self.recommendation_table.rowCount()):
                cost_item = self.recommendation_table.item(row, 3)
                cost = self.parse_float(cost_item.text() if cost_item else "")
                if cost is not None and cost < best_cost:
                    best_cost = cost
                    best_row = row
            posto = self.recommendation_table.item(best_row, 1).text()
            comb = self.recommendation_table.item(best_row, 2).text()
            self.card_best_station_value.setText(f"{posto} | {comb} | R$ {best_cost:.2f}/km")
        else:
            self.card_best_station_value.setText("-")

    def bootstrap_vehicle_km_map(self):
        for row in range(self.fuel_table.rowCount()):
            vehicle_item = self.fuel_table.item(row, 1)
            km_end_item = self.fuel_table.item(row, 8)
            if not vehicle_item or not km_end_item:
                continue
            vehicle = vehicle_item.text().strip()
            km_end = self.parse_float(km_end_item.text())
            if vehicle and km_end is not None:
                prev = self.vehicle_km_map.get(vehicle)
                if prev is None or km_end > prev:
                    self.vehicle_km_map[vehicle] = km_end

    def refresh_dashboard_indicators(self):
        # Premium: maior km/l médio por motorista
        fuel_by_driver = defaultdict(list)
        for row in range(self.fuel_table.rowCount()):
            d_item = self.fuel_table.item(row, 2)
            k_item = self.fuel_table.item(row, 9)
            if not d_item or not k_item:
                continue
            d = d_item.text().strip()
            k = self.parse_float(k_item.text())
            if d and k is not None and k > 0:
                fuel_by_driver[d].append(k)
        if fuel_by_driver:
            best_driver = max(fuel_by_driver.items(), key=lambda it: sum(it[1]) / len(it[1]))
            avg = sum(best_driver[1]) / len(best_driver[1])
            self.card_premium_value.setText(f"{best_driver[0]} | {avg:.2f} km/l")
        else:
            self.card_premium_value.setText("-")

        # Ofensor: maior número de multas
        fine_count = defaultdict(int)
        for row in range(self.fines_table.rowCount()):
            d_item = self.fines_table.item(row, 1)
            if d_item and d_item.text().strip():
                fine_count[d_item.text().strip()] += 1
        if fine_count:
            offender, qty = max(fine_count.items(), key=lambda it: it[1])
            self.card_offender_value.setText(f"{offender} | {qty} multa(s)")
        else:
            self.card_offender_value.setText("-")
