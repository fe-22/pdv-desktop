from __future__ import annotations

import base64
import hmac
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import parse_qs, urlencode, urlparse

import bcrypt

from app.core.config import settings
from app.db.clients_schema import ensure_clients_schema


TOKEN_PREFIX = "fthec1"
PASSWORD_HASH_PREFIXES = ("$2a$", "$2b$", "$2y$")
LICENSE_KEY_PATTERN = re.compile(r"\b[0-9A-F]{4}(?:-[0-9A-F]{4}){3}\b", re.IGNORECASE)

CLIENT_FIELDS = (
    "razao_social",
    "nome_fantasia",
    "cnpj",
    "ie",
    "im",
    "cep",
    "endereco",
    "numero",
    "bairro",
    "cidade",
    "uf",
    "telefone",
    "email",
    "login",
    "business_type",
    "expiry_date",
    "license_key",
    "status",
)


class ActivationError(ValueError):
    pass


@dataclass(frozen=True)
class ActivationResult:
    login: str
    company_name: str
    created: bool
    expiry_date: str


def is_password_hash(value: str | None) -> bool:
    password = (value or "").strip()
    return password.startswith(PASSWORD_HASH_PREFIXES)


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("ascii")


def normalize_password_storage(password_or_hash: str) -> str:
    value = (password_or_hash or "").strip()
    if not value:
        raise ActivationError("Senha ausente para gerar ativacao.")
    if is_password_hash(value):
        return value
    return hash_password(value)


def verify_password(candidate: str, stored: str | None) -> bool:
    stored_value = (stored or "").strip()
    if not stored_value:
        return False
    if is_password_hash(stored_value):
        try:
            return bcrypt.checkpw(candidate.encode("utf-8"), stored_value.encode("ascii"))
        except (TypeError, ValueError):
            return False
    return hmac.compare_digest(candidate, stored_value)


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def _sign(payload_part: str) -> str:
    secret = (settings.activation_secret or "fthec-local-activation-v1").encode("utf-8")
    signature = hmac.new(secret, payload_part.encode("ascii"), sha256).digest()
    return _b64_encode(signature)


def build_activation_payload(client_data: dict, password: str | None = None, password_hash: str | None = None) -> dict:
    login = str(client_data.get("login") or "").strip()
    if not login:
        raise ActivationError("Login ausente para gerar ativacao.")

    stored_hash = normalize_password_storage(password_hash or password or str(client_data.get("password") or ""))
    payload = {field: str(client_data.get(field) or "").strip() for field in CLIENT_FIELDS}
    payload.update(
        {
            "version": 1,
            "login": login,
            "password_hash": stored_hash,
            "status": payload.get("status") or "Ativo",
            "issued_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )
    return payload


def create_activation_token(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_part = _b64_encode(body)
    return f"{TOKEN_PREFIX}.{payload_part}.{_sign(payload_part)}"


def create_activation_link(token: str, base_url: str | None = None) -> str:
    base = (base_url or settings.activation_base_url or "").strip()
    if not base:
        return token
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}{urlencode({'token': token})}"


def extract_activation_token(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        raise ActivationError("Informe o link de ativacao gerado no Command Center.")
    if raw.startswith(f"{TOKEN_PREFIX}."):
        return raw

    parsed = urlparse(raw)
    for source in (parsed.query, parsed.fragment):
        values = parse_qs(source)
        for key in ("token", "activation_token"):
            if values.get(key):
                return values[key][0].strip()

    marker = "token="
    if marker in raw:
        return raw.split(marker, 1)[1].split("&", 1)[0].strip()
    if LICENSE_KEY_PATTERN.search(raw):
        raise ActivationError(
            "Isso parece ser a chave da licenca, nao o link de ativacao. "
            "No Command Center, use o botao de corrente para copiar o link de ativacao completo."
        )
    raise ActivationError("Link de ativacao nao encontrado no texto informado.")


def parse_activation_token(text: str) -> dict:
    token = extract_activation_token(text)
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise ActivationError("Formato de token invalido.")

    payload_part, signature = parts[1], parts[2]
    expected = _sign(payload_part)
    if not hmac.compare_digest(signature, expected):
        raise ActivationError("Token de ativacao invalido ou alterado.")

    try:
        payload = json.loads(_b64_decode(payload_part).decode("utf-8"))
    except Exception as exc:
        raise ActivationError("Nao foi possivel ler o token de ativacao.") from exc

    if int(payload.get("version") or 0) != 1:
        raise ActivationError("Versao de token nao suportada.")
    if not str(payload.get("login") or "").strip():
        raise ActivationError("Token sem login.")
    if not is_password_hash(str(payload.get("password_hash") or "")):
        raise ActivationError("Token sem hash de senha valido.")
    return payload


def apply_activation_token(token_text: str) -> ActivationResult:
    payload = parse_activation_token(token_text)
    ensure_clients_schema()

    row_values = {
        "razao_social": payload.get("razao_social") or payload.get("login") or "",
        "nome_fantasia": payload.get("nome_fantasia") or "",
        "cnpj": payload.get("cnpj") or "",
        "ie": payload.get("ie") or "",
        "im": payload.get("im") or "",
        "cep": payload.get("cep") or "",
        "endereco": payload.get("endereco") or "",
        "numero": payload.get("numero") or "",
        "bairro": payload.get("bairro") or "",
        "cidade": payload.get("cidade") or "",
        "uf": payload.get("uf") or "",
        "telefone": payload.get("telefone") or "",
        "email": payload.get("email") or "",
        "login": payload.get("login") or "",
        "password": payload.get("password_hash") or "",
        "business_type": payload.get("business_type") or "vendas,financeiro,estoque",
        "expiry_date": payload.get("expiry_date") or "",
        "license_key": payload.get("license_key") or "",
        "status": payload.get("status") or "Ativo",
    }

    conn = sqlite3.connect(settings.db_file_path)
    try:
        cursor = conn.cursor()
        existing = cursor.execute(
            "SELECT id FROM clients WHERE lower(trim(login)) = lower(trim(?))",
            (row_values["login"],),
        ).fetchone()
        if existing:
            assignments = ", ".join(f"{column}=?" for column in row_values if column != "login")
            values = [value for column, value in row_values.items() if column != "login"]
            values.append(existing[0])
            cursor.execute(f"UPDATE clients SET {assignments} WHERE id=?", values)
            created = False
        else:
            columns = ", ".join(row_values.keys())
            placeholders = ", ".join("?" for _ in row_values)
            cursor.execute(
                f"INSERT INTO clients ({columns}) VALUES ({placeholders})",
                list(row_values.values()),
            )
            created = True
        conn.commit()
    finally:
        conn.close()

    return ActivationResult(
        login=str(row_values["login"]),
        company_name=str(row_values["razao_social"]),
        created=created,
        expiry_date=str(row_values["expiry_date"]),
    )
