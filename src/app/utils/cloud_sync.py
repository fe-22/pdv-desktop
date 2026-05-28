import os
import hashlib
import shutil
import requests
import sqlite3
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from app.core.config import settings
from app.core.security_vault import SecurityVault 

class CloudSyncEngine(QThread):
    sync_finished = Signal(bool, str)

    def __init__(self, db_path=None, unit_id="001", sync_url="http://127.0.0.1:8765/api/fthec/sync"):
        super().__init__()
        self.db_path = db_path or settings.db_file_path
        self.unit_id = unit_id
        self.sync_url = sync_url
        self.master_key = b'kMh_vT8Y1P9I6Q9G1Y8_m8_T9K_v5L_v7X_9R_9I_20='

    def run(self):
        vault_path = None
        try:
            if not os.path.exists(self.db_path):
                self.sync_finished.emit(False, "Arquivo de banco de dados não encontrado.")
                return

            with open(self.db_path, "rb") as f:
                file_hash = hashlib.md5(f.read()).hexdigest()

            vault_path = SecurityVault.criptografar_arquivo(self.db_path, self.master_key)

            self.enviar_resumo_vendas(file_hash)

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_dir = Path(settings.cloud_backup_dir)
            backup_dir.mkdir(parents=True, exist_ok=True)

            backup_name = backup_dir / f"backup_{timestamp}.db.vault"
            shutil.copy2(vault_path, backup_name)

            # 6. LIMPEZA DE RASTROS
            if vault_path and os.path.exists(vault_path):
                os.remove(vault_path)

            self.sync_finished.emit(
                True, 
                f"Sincronização FTHEC concluída.\nIntegridade: {file_hash[:8]}..."
            )

        except Exception as e:
            if vault_path and os.path.exists(vault_path):
                os.remove(vault_path)
            self.sync_finished.emit(False, f"Falha na Sincronização: {str(e)}")

    def enviar_resumo_vendas(self, checksum):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(sales)")
            sales_cols = {row[1] for row in cursor.fetchall()}
            if "total" in sales_cols or "total_value" in sales_cols:
                total_column = "total" if "total" in sales_cols else "total_value"
                cursor.execute(f"SELECT SUM(COALESCE({total_column}, 0)) FROM sales")
                total = cursor.fetchone()[0] or 0.0
            else:
                total = 0.0
            
            payload = {
                "unit_id": self.unit_id, 
                "total_sales": total,
                "last_checksum": checksum,
                "timestamp": datetime.now().isoformat()
            }
            
            response = requests.post(self.sync_url, json=payload, timeout=8)
            
            if response.status_code == 200:
                print(f"📡 [FTHEC SYNC] Telemetria entregue: R$ {total:.2f}")
            else:
                print(f"⚠️ [FTHEC SYNC] Erro no servidor: {response.status_code}")
            
            conn.close()
        except Exception as e:
            print(f"⚠️ [FTHEC SYNC] Falha de conexão: {str(e)}")
