import os
import shutil
import sys
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

APP_NAME = "FTHEC ERP"
APP_PUBLISHER = "FTHEC"
APP_VERSION = "0.1.0"

# --- CALCULO DE CAMINHO ABSOLUTO ---
CORE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(CORE_DIR, "..", "..", ".."))


def _default_app_data_dir() -> str:
    configured = os.getenv("FTHEC_DATA_DIR", "").strip()
    if configured:
        return os.path.abspath(os.path.expanduser(configured))

    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
    if base:
        return os.path.join(base, APP_NAME)

    return os.path.join(str(Path.home()), f".{APP_NAME.lower().replace(' ', '_')}")


DEFAULT_APP_DATA_DIR = _default_app_data_dir()
DB_FILE = os.path.join(DEFAULT_APP_DATA_DIR, "storage.db")


def _normalize_path(path: str, base_dir: str) -> str:
    expanded = os.path.expanduser(path)
    is_windows_abs = len(expanded) >= 2 and expanded[1] == ":"
    is_posix_abs = expanded.startswith("/")
    if is_windows_abs or is_posix_abs:
        return os.path.abspath(expanded)
    return os.path.abspath(os.path.join(base_dir, expanded))


def _sqlite_file_path_from_url(raw_url: str | None, base_dir: str | None = None) -> str:
    app_data_dir = base_dir or DEFAULT_APP_DATA_DIR
    raw = (raw_url or "").strip()
    if not raw:
        return os.path.join(app_data_dir, "storage.db")

    lowered = raw.lower()
    if not lowered.startswith("sqlite"):
        return os.path.join(app_data_dir, "storage.db")

    if ":///" in raw:
        path = raw.split(":///", 1)[1]
    elif "://" in raw:
        path = raw.split("://", 1)[1]
    else:
        path = raw.split(":", 1)[-1]

    path = (path or "").strip()
    if not path:
        return os.path.join(app_data_dir, "storage.db")
    if path == ":memory:":
        return path

    path = path.replace("\\", "/")
    if path.startswith("/./"):
        path = path[1:]  # /./storage.db -> ./storage.db
    if path.startswith("/../"):
        path = path[1:]  # /../x -> ../x
    if len(path) >= 3 and path[0] == "/" and path[2] == ":":
        path = path[1:]  # /C:/... -> C:/...

    is_windows_abs = len(path) >= 2 and path[1] == ":"
    is_posix_abs = path.startswith("/")
    if is_windows_abs or is_posix_abs:
        return os.path.abspath(path)
    return os.path.abspath(os.path.join(app_data_dir, path))


def _sqlite_url_from_file_path(path: str) -> str:
    if path == ":memory:":
        return "sqlite+aiosqlite:///:memory:"
    normalized = path.replace("\\", "/")
    return f"sqlite+aiosqlite:///{normalized}"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", 
        env_file_encoding="utf-8", 
        case_sensitive=False,
        extra="ignore" # Evita erros se houver variáveis extras no .env
    )

    app_env: str = Field(default="dev", validation_alias="APP_ENV")
    app_version: str = Field(default=APP_VERSION, validation_alias="APP_VERSION")
    api_host: str = Field(default="127.0.0.1", validation_alias="API_HOST")
    api_port: int = Field(default=8765, validation_alias="API_PORT")
    api_base_url: str = Field(default="http://127.0.0.1:8765", validation_alias="API_BASE_URL")
    update_manifest_url: str | None = Field(default=None, validation_alias="UPDATE_MANIFEST_URL")
    activation_base_url: str = Field(default="https://fthec.com.br/instalar", validation_alias="ACTIVATION_BASE_URL")
    activation_secret: str = Field(default="fthec-local-activation-v1", validation_alias="FTHEC_ACTIVATION_SECRET")
    app_data_dir_override: str | None = Field(default=None, validation_alias="FTHEC_DATA_DIR")
    
    # URL usada pelo SQLAlchemy (Async)
    # Aceita DATABASE_URL (padrão) e DB_URL (legado)
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    db_url_legacy: str | None = Field(default=None, validation_alias="DB_URL")
    db_file_path_override: str | None = Field(default=None, validation_alias="DB_FILE_PATH")

    @property
    def app_data_dir(self) -> str:
        configured = (self.app_data_dir_override or "").strip()
        if configured:
            return os.path.abspath(os.path.expanduser(configured))
        return DEFAULT_APP_DATA_DIR

    @property
    def settings_file_path(self) -> str:
        return os.path.join(self.app_data_dir, "settings.json")

    @property
    def backup_dir(self) -> str:
        return os.path.join(self.app_data_dir, "backups")

    @property
    def cloud_backup_dir(self) -> str:
        return os.path.join(self.app_data_dir, "cloud_backups")

    @property
    def custom_assets_dir(self) -> str:
        return os.path.join(self.app_data_dir, "assets")

    @property
    def effective_database_url(self) -> str:
        raw = self.database_url or self.db_url_legacy or "sqlite+aiosqlite:///./storage.db"
        if not raw.lower().startswith("sqlite"):
            return raw
        return _sqlite_url_from_file_path(_sqlite_file_path_from_url(raw, self.app_data_dir))

    @property
    def db_file_path(self) -> str:
        if self.db_file_path_override:
            return _normalize_path(self.db_file_path_override, self.app_data_dir)
        raw = self.database_url or self.db_url_legacy or "sqlite+aiosqlite:///./storage.db"
        return _sqlite_file_path_from_url(raw, self.app_data_dir)

settings = Settings()


def legacy_db_candidates() -> list[Path]:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        bundle_dir = Path(getattr(sys, "_MEIPASS", ""))
        if str(bundle_dir):
            candidates.extend(
                [
                    bundle_dir / "seed" / "storage.db",
                    bundle_dir / "storage.db",
                ]
            )

    candidates.extend(
        [
            Path(PROJECT_ROOT) / "release" / "seed" / "storage.db",
            Path(PROJECT_ROOT) / "storage.db",
            Path(PROJECT_ROOT) / "test.db",
        ]
    )

    unique_candidates: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.abspath(str(candidate))
        if key in seen:
            continue
        seen.add(key)
        unique_candidates.append(candidate)
    return unique_candidates


def ensure_app_data_layout() -> None:
    """Create local user data directories and seed the new DB from legacy files."""
    data_dir = Path(settings.app_data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    for directory in (
        Path(settings.backup_dir),
        Path(settings.cloud_backup_dir),
        Path(settings.custom_assets_dir),
        Path(settings.backup_dir) / "cupons",
    ):
        directory.mkdir(parents=True, exist_ok=True)

    db_path = Path(settings.db_file_path)
    if str(db_path) == ":memory:":
        return

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        return

    target = db_path.resolve()
    for legacy_path in legacy_db_candidates():
        try:
            if not legacy_path.exists() or legacy_path.resolve() == target:
                continue
            shutil.copy2(legacy_path, db_path)
            print(f"Banco local inicializado a partir de: {legacy_path}")
            break
        except Exception as exc:
            print(f"Nao foi possivel copiar banco legado {legacy_path}: {exc}")
