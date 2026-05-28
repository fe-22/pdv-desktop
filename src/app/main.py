import sys
import os
import time
import threading
import traceback
import uvicorn
from datetime import datetime
from pathlib import Path


def _configure_stdio():
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_configure_stdio()

# --- 1. CONFIGURAÇÃO DE CAMINHOS ---
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if BASE_DIR not in sys.path:
    sys.path.append(BASE_DIR)

# --- 2. IMPORTAÇÕES ---
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from PySide6.QtGui import QIcon

try:
    from app.ui.main_window import MainWindow
    from app.core.config import settings, ensure_app_data_layout
    from app.core.updater import notify_if_update_available
    try:
        from app.db.migrations import MigrationEngine
    except ImportError:
        MigrationEngine = None
except ImportError as e:
    print("\n❌ ERRO CRÍTICO DE IMPORTAÇÃO:")
    print(f"Não foi possível encontrar os módulos do sistema.")
    print(f"Detalhe do erro: {e}")
    print(f"Caminho base tentado: {BASE_DIR}")
    sys.exit(1)

ensure_app_data_layout()

API_PORT = settings.api_port
API_HOST = settings.api_host
API_URL = f"http://{API_HOST}:{API_PORT}"
DB_PATH = settings.db_file_path

# --- 3. AUTO-MIGRAÇÃO ---
def run_database_migrations():
    print("🛠️ Verificando banco de dados...")
    if MigrationEngine:
        try:
            MigrationEngine.check_and_migrate(DB_PATH)
        except Exception as e:
            print(f"⚠️ Aviso: Falha na migração: {e}")

# --- 4. SERVIDOR API ---
def start_server():
    print(f"🚀 Iniciando Servidor em {API_URL}...")
    try:
        from app.api.server import app as fastapi_app
        uvicorn.run(fastapi_app, host=API_HOST, port=API_PORT, log_level="error")
    except Exception as e:
        print(f"❌ Erro no servidor: {e}")

# --- 5. EXECUÇÃO PRINCIPAL ---
def main():
    app = QApplication(sys.argv)
    app.setApplicationName("FTHEC ERP")
    app.setApplicationVersion(settings.app_version)

    try:
        candidates = []
        if getattr(sys, 'frozen', False):
            bundle_dir = Path(sys._MEIPASS)
            candidates.extend([
                bundle_dir / "app" / "ui" / "assets" / "icon" / "logo.png",
                bundle_dir / "app" / "ui" / "assets" / "logo.png",
                bundle_dir / "assets" / "icon" / "logo.png",
                bundle_dir / "assets" / "logo.png",
            ])

        source_dir = Path(__file__).resolve().parent
        candidates.extend([
            source_dir / "ui" / "assets" / "icon" / "logo.png",
            source_dir / "ui" / "assets" / "logo.png",
            source_dir.parent / "assets" / "icon" / "logo.png",
            source_dir.parent / "assets" / "logo.png",
        ])

        icon_path = next((path for path in candidates if path.exists()), None)
        if icon_path:
            app.setWindowIcon(QIcon(str(icon_path)))
    except Exception:
        pass

    run_database_migrations()

    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()

    print("⏳ Iniciando interface...")
    time.sleep(1)

    try:
        window = MainWindow(api_base_url=API_URL)
        window.show()
        QTimer.singleShot(2500, lambda: notify_if_update_available(window))
        
        # --- EXECUÇÃO DO APP ---
        exit_code = app.exec()
        
        # --- GATILHO DE BACKUP DE SEGURANÇA AO FECHAR ---
        print("🛡️ Iniciando backup de segurança...")
        try:
            from app.utils.backup_engine import BackupEngine
            path_backup = BackupEngine.realizar_backup()
            if path_backup:
                print(f"✅ Backup concluído: {path_backup}")
        except Exception as be:
            print(f"⚠️ Falha no motor de backup: {be}")
        
        sys.exit(exit_code)
        
    except Exception as e:
        error_msg = f"Erro fatal ao abrir janela:\n{str(e)}\n\n{traceback.format_exc()}"
        print(error_msg)
        QMessageBox.critical(None, "Erro Fatal", error_msg)
        sys.exit(1)

if __name__ == "__main__":
    main()
