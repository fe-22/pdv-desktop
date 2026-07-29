from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from app.core.activation import hash_password, is_password_hash  # noqa: E402
from app.db.clients_schema import CLIENT_COLUMNS  # noqa: E402


def quote_identifier(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def default_source_candidates(root: Path) -> list[Path]:
    candidates: list[Path] = []

    data_dir = os.getenv("FTHEC_DATA_DIR", "").strip()
    if data_dir:
        candidates.append(Path(os.path.expanduser(data_dir)) / "storage.db")

    for env_name in ("LOCALAPPDATA", "APPDATA"):
        base = os.getenv(env_name, "").strip()
        if base:
            candidates.append(Path(base) / "FTHEC ERP" / "storage.db")

    candidates.extend(
        [
            root / "storage.db",
            root / "test.db",
        ]
    )

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate.expanduser().resolve(strict=False)).lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def find_source_db(root: Path, explicit_source: str | None, target: Path) -> Path:
    if explicit_source:
        source = Path(os.path.expanduser(explicit_source))
        if source.exists():
            return source
        raise FileNotFoundError(f"Banco de origem informado nao existe: {source}")

    target_key = str(target.expanduser().resolve(strict=False)).lower()
    for candidate in default_source_candidates(root):
        candidate_key = str(candidate.expanduser().resolve(strict=False)).lower()
        if candidate_key == target_key:
            continue
        if candidate.exists():
            return candidate

    raise FileNotFoundError(
        "Nenhum banco de origem encontrado. Informe --source ou abra o app uma vez "
        "para criar %LOCALAPPDATA%\\FTHEC ERP\\storage.db."
    )


def source_has_clients(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='clients'"
    ).fetchone()
    return row is not None


def read_clients(source: Path) -> tuple[list[dict[str, object]], int, int]:
    conn = sqlite3.connect(source)
    conn.row_factory = sqlite3.Row
    try:
        if not source_has_clients(conn):
            raise RuntimeError(f"O banco de origem nao possui tabela clients: {source}")

        source_columns = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(clients)").fetchall()
        }
        required = {"login", "password"}
        missing = required - source_columns
        if missing:
            raise RuntimeError(
                "Tabela clients sem colunas obrigatorias: " + ", ".join(sorted(missing))
            )

        select_columns = [name for name in CLIENT_COLUMNS if name in source_columns]
        sql = (
            "SELECT "
            + ", ".join(quote_identifier(column) for column in select_columns)
            + " FROM clients WHERE login IS NOT NULL AND trim(login) <> '' ORDER BY id"
        )

        rows: list[dict[str, object]] = []
        seen_logins: set[str] = set()
        plain_passwords = 0
        empty_passwords = 0

        for row in conn.execute(sql).fetchall():
            login = str(row["login"] or "").strip()
            key = login.lower()
            if key in seen_logins:
                raise RuntimeError(f"Login duplicado na origem: {login}")
            seen_logins.add(key)

            values = {name: row[name] if name in row.keys() else None for name in CLIENT_COLUMNS}
            values["login"] = login

            password = str(values.get("password") or "").strip()
            if not password:
                empty_passwords += 1
            elif not is_password_hash(password):
                values["password"] = hash_password(password)
                plain_passwords += 1

            rows.append(values)

        if not rows:
            raise RuntimeError(f"Nenhum cliente com login encontrado em: {source}")

        return rows, plain_passwords, empty_passwords
    finally:
        conn.close()


def write_seed(target: Path, rows: list[dict[str, object]]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp")
    if tmp.exists():
        tmp.unlink()

    conn = sqlite3.connect(tmp)
    try:
        columns_sql = ",\n                ".join(
            f"{quote_identifier(name)} {definition}"
            for name, definition in CLIENT_COLUMNS.items()
        )
        conn.execute(
            f"""
            CREATE TABLE clients (
                {columns_sql}
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_clients_login
            ON clients(login)
            WHERE login IS NOT NULL AND trim(login) <> ''
            """
        )

        columns = list(CLIENT_COLUMNS.keys())
        placeholders = ", ".join("?" for _ in columns)
        quoted_columns = ", ".join(quote_identifier(column) for column in columns)
        sql = f"INSERT INTO clients ({quoted_columns}) VALUES ({placeholders})"
        conn.executemany(sql, [[row.get(column) for column in columns] for row in rows])
        conn.commit()
    finally:
        conn.close()

    tmp.replace(target)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Gera release/seed/storage.db com os clientes e hashes de senha."
    )
    parser.add_argument("--root", default=str(ROOT), help="Raiz do projeto.")
    parser.add_argument("--source", default=None, help="Banco storage.db de origem.")
    parser.add_argument(
        "--target",
        default=str(ROOT / "release" / "seed" / "storage.db"),
        help="Banco seed de destino.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.root).resolve()
    target = Path(args.target).resolve()

    try:
        source = find_source_db(root, args.source, target)
        rows, plain_passwords, empty_passwords = read_clients(source)
        write_seed(target, rows)
    except Exception as exc:
        print(f"ERRO ao gerar seed de clientes: {exc}", file=sys.stderr)
        return 1

    print(f"Seed de clientes gerado: {target}")
    print(f"Origem: {source}")
    print(f"Clientes: {len(rows)}")
    if plain_passwords:
        print(f"Senhas em texto puro convertidas para bcrypt: {plain_passwords}")
    if empty_passwords:
        print(f"Aviso: clientes sem senha no seed: {empty_passwords}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
