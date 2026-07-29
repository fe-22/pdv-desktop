from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

import requests

from app.core.config import settings


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    notes: str = ""
    sha256: str = ""
    mandatory: bool = False


def _version_key(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", str(value or ""))
    if not parts:
        return (0,)
    return tuple(int(part) for part in parts)


def _is_newer(remote_version: str, current_version: str) -> bool:
    remote = _version_key(remote_version)
    current = _version_key(current_version)
    size = max(len(remote), len(current))
    return remote + (0,) * (size - len(remote)) > current + (0,) * (size - len(current))


def _update_from_manifest(data: dict[str, Any]) -> UpdateInfo | None:
    version = str(data.get("version") or "").strip()
    download_url = str(data.get("download_url") or "").strip()
    if not version or not download_url:
        return None
    if not _is_newer(version, settings.app_version):
        return None
    return UpdateInfo(
        version=version,
        download_url=download_url,
        notes=str(data.get("notes") or "").strip(),
        sha256=str(data.get("sha256") or "").strip(),
        mandatory=bool(data.get("mandatory", False)),
    )


def check_for_update(timeout: float = 4.0) -> UpdateInfo | None:
    manifest_url = str(settings.update_manifest_url or "").strip()
    if not manifest_url:
        return None

    response = requests.get(manifest_url, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        return None
    return _update_from_manifest(payload)


def notify_if_update_available(parent=None) -> None:
    try:
        update = check_for_update()
    except Exception as exc:
        print(f"Nao foi possivel verificar atualizacoes: {exc}")
        return

    if not update:
        return

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox

    message = QMessageBox(parent)
    message.setIcon(QMessageBox.Information)
    message.setWindowTitle("Atualizacao disponivel")
    text = f"Existe uma nova versao do FTHEC ERP Enterprise: {update.version}."
    if update.notes:
        text += f"\n\nNotas:\n{update.notes}"
    if update.mandatory:
        text += "\n\nEsta atualizacao foi marcada como obrigatoria."
    message.setText(text)

    download_button = message.addButton("Baixar atualizacao", QMessageBox.AcceptRole)
    message.addButton("Depois", QMessageBox.RejectRole)
    message.exec()

    if message.clickedButton() == download_button:
        QDesktopServices.openUrl(QUrl(update.download_url))
