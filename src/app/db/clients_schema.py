from __future__ import annotations

import sqlite3

from app.core.config import settings


CLIENT_COLUMNS: dict[str, str] = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "razao_social": "TEXT",
    "nome_fantasia": "TEXT",
    "cnpj": "TEXT",
    "ie": "TEXT",
    "im": "TEXT",
    "cep": "TEXT",
    "endereco": "TEXT",
    "numero": "TEXT",
    "bairro": "TEXT",
    "cidade": "TEXT",
    "uf": "TEXT",
    "telefone": "TEXT",
    "email": "TEXT",
    "login": "TEXT",
    "password": "TEXT",
    "business_type": "TEXT",
    "expiry_date": "TEXT",
    "license_key": "TEXT",
    "status": "TEXT DEFAULT 'Ativo'",
}


def ensure_clients_schema(db_path: str | None = None) -> None:
    conn = sqlite3.connect(db_path or settings.db_file_path)
    try:
        cursor = conn.cursor()
        columns_sql = ",\n                ".join(
            f"{name} {definition}" for name, definition in CLIENT_COLUMNS.items()
        )
        cursor.execute(
            f"""
            CREATE TABLE IF NOT EXISTS clients (
                {columns_sql}
            )
            """
        )

        cursor.execute("PRAGMA table_info(clients)")
        existing = {str(row[1]) for row in cursor.fetchall()}
        for name, definition in CLIENT_COLUMNS.items():
            if name == "id" or name in existing:
                continue
            cursor.execute(f"ALTER TABLE clients ADD COLUMN {name} {definition}")

        cursor.execute(
            """
            UPDATE clients
               SET status = 'Ativo'
             WHERE status IS NULL OR trim(status) = ''
            """
        )
        cursor.execute(
            """
            UPDATE clients
               SET razao_social = COALESCE(NULLIF(razao_social, ''), login)
             WHERE razao_social IS NULL OR trim(razao_social) = ''
            """
        )

        try:
            cursor.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS ux_clients_login
                ON clients(login)
                WHERE login IS NOT NULL AND trim(login) <> ''
                """
            )
        except sqlite3.IntegrityError:
            pass

        conn.commit()
    finally:
        conn.close()
