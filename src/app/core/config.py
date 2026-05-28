import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# --- CÁLCULO DE CAMINHO ABSOLUTO (FIM DO BANCO FANTASMA) ---
# Pega a pasta onde este arquivo está (src/app/core)
CORE_DIR = os.path.dirname(os.path.abspath(__file__))
# Sobe níveis para chegar na raiz do projeto (erp_pdv)
PROJECT_ROOT = os.path.abspath(os.path.join(CORE_DIR, "..", "..", ".."))
# Define o arquivo do banco na raiz
DB_FILE = os.path.join(PROJECT_ROOT, "storage.db")


def _sqlite_file_path_from_url(raw_url: str | None) -> str:
    raw = (raw_url or "").strip()
    if not raw:
        return DB_FILE

    lowered = raw.lower()
    if not lowered.startswith("sqlite"):
        return DB_FILE

    if ":///" in raw:
        path = raw.split(":///", 1)[1]
    elif "://" in raw:
        path = raw.split("://", 1)[1]
    else:
        path = raw.split(":", 1)[-1]

    path = (path or "").strip()
    if not path:
        return DB_FILE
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
    return os.path.abspath(os.path.join(PROJECT_ROOT, path))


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
    api_host: str = Field(default="127.0.0.1", validation_alias="API_HOST")
    api_port: int = Field(default=8765, validation_alias="API_PORT")
    api_base_url: str = Field(default="http://127.0.0.1:8765", validation_alias="API_BASE_URL")
    
    # URL usada pelo SQLAlchemy (Async)
    # Aceita DATABASE_URL (padrão) e DB_URL (legado)
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    db_url_legacy: str | None = Field(default=None, validation_alias="DB_URL")
    db_file_path_override: str | None = Field(default=None, validation_alias="DB_FILE_PATH")

    @property
    def effective_database_url(self) -> str:
        raw = self.database_url or self.db_url_legacy or f"sqlite+aiosqlite:///{DB_FILE}"
        if not raw.lower().startswith("sqlite"):
            return raw
        return _sqlite_url_from_file_path(_sqlite_file_path_from_url(raw))

    @property
    def db_file_path(self) -> str:
        if self.db_file_path_override:
            return os.path.abspath(os.path.join(PROJECT_ROOT, self.db_file_path_override))
        raw = self.database_url or self.db_url_legacy or f"sqlite+aiosqlite:///{DB_FILE}"
        return _sqlite_file_path_from_url(raw)

settings = Settings()
