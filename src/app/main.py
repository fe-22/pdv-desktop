import sys
import os
import time
import threading
import traceback
import httpx
import logging
import uvicorn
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
    from app.ui import orders_page as orders_page_module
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


def configure_runtime_logging() -> Path:
    log_dir = Path(settings.app_data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "runtime.log"
    console_log_path = log_dir / "console.log"

    logging.basicConfig(
        filename=str(log_path),
        filemode="a",
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(threadName)s | %(name)s | %(message)s",
        encoding="utf-8",
        force=True,
    )

    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        try:
            if stream is not None:
                stream.write("")
                continue
        except Exception:
            pass
        setattr(sys, stream_name, open(console_log_path, "a", encoding="utf-8", buffering=1))

    logging.info("Runtime log iniciado em %s", log_path)
    logging.info("Console log iniciado em %s", console_log_path)
    return log_path


RUNTIME_LOG_PATH = configure_runtime_logging()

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
    logging.info("Iniciando servidor API em %s", API_URL)
    try:
        from app.api.server import app as fastapi_app
        uvicorn.run(
            fastapi_app,
            host=API_HOST,
            port=API_PORT,
            log_level="error",
            access_log=False,
            loop="asyncio",
            http="h11",
        )
    except Exception as e:
        logging.exception("Erro ao iniciar servidor API")
        print(f"❌ Erro no servidor: {e}")


def wait_for_api_ready(timeout: float = 12.0) -> bool:
    print("⏳ Aguardando API local...")
    deadline = time.monotonic() + timeout
    last_error = None

    while time.monotonic() < deadline:
        try:
            with httpx.Client(base_url=API_URL, timeout=0.75) as client:
                response = client.get("/health")
                if response.status_code == 200:
                    print("✅ API local pronta.")
                    return True
                last_error = f"HTTP {response.status_code}"
        except Exception as exc:
            last_error = exc
        time.sleep(0.25)

    print(f"⚠️ API local não respondeu em {timeout:.0f}s: {last_error}")
    logging.warning("API local nao respondeu em %.0fs: %s", timeout, last_error)
    return False

# --- 5. EXECUÇÃO PRINCIPAL ---
def main():
    app = QApplication(sys.argv)
    app.setApplicationName("FTHEC ERP Enterprise")
    app.setApplicationVersion(settings.app_version)
    print(f"[DIAG] orders_page carregado: {Path(orders_page_module.__file__).resolve()}")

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
    api_ready = wait_for_api_ready()
    if not api_ready:
        QMessageBox.warning(
            None,
            "API local",
            "A API local ainda não respondeu. Algumas telas podem ficar sem dados até o serviço iniciar.\n\n"
            f"Pasta de logs: {RUNTIME_LOG_PATH.parent}",
        )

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
