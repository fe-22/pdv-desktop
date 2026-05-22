import os
import shutil
from datetime import datetime
import sqlite3
from pathlib import Path

from app.core.config import settings
from app.core.security_vault import SecurityVault

class BackupEngine:
    BACKUP_DIR = "backups"
    BACKUP_PREFIX = "backup_fthec"
    ENV_BACKUP_KEY = "BACKUP_FERNET_KEY"
    ENV_KEEP_LAST = "BACKUP_KEEP_LAST"
    ENV_KEEP_DAYS = "BACKUP_KEEP_DAYS"

    @staticmethod
    def _cleanup_old_backups(backup_dir: Path):
        keep_last = int(os.getenv(BackupEngine.ENV_KEEP_LAST, "30"))
        keep_days = int(os.getenv(BackupEngine.ENV_KEEP_DAYS, "30"))
        now_ts = datetime.now().timestamp()

        backups = sorted(
            backup_dir.glob(f"{BackupEngine.BACKUP_PREFIX}_*.db.vault"),
            key=lambda p: p.stat().st_mtime,
            reverse=True
        )

        # Apaga excedentes por quantidade
        for old in backups[keep_last:]:
            try:
                old.unlink(missing_ok=True)
            except Exception as e:
                print(f"⚠️ Falha ao remover backup antigo (quantidade): {old.name} -> {e}")

        # Apaga por idade
        max_age_seconds = keep_days * 24 * 60 * 60
        for f in backups[:keep_last]:
            age = now_ts - f.stat().st_mtime
            if age > max_age_seconds:
                try:
                    f.unlink(missing_ok=True)
                except Exception as e:
                    print(f"⚠️ Falha ao remover backup antigo (idade): {f.name} -> {e}")

    @staticmethod
    def realizar_backup():
        """Cria backup criptografado do banco principal e aplica retenção."""
        db_path = Path(settings.db_file_path)
        backup_dir = Path(BackupEngine.BACKUP_DIR)
        fernet_key = os.getenv(BackupEngine.ENV_BACKUP_KEY, "").strip()
        
        if not db_path.exists():
            print(f"⚠️ Banco não encontrado para backup: {db_path}")
            return False

        if not fernet_key:
            print(
                f"❌ Backup não executado: variável {BackupEngine.ENV_BACKUP_KEY} não configurada."
            )
            return False

        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        temp_plain = backup_dir / f"{BackupEngine.BACKUP_PREFIX}_{timestamp}.db"
        
        try:
            # Garante que o banco não está travado antes de copiar
            conn = sqlite3.connect(str(db_path))
            conn.execute("PRAGMA wal_checkpoint(FULL)")
            conn.close()
            
            # Cópia temporária em claro (logo removida após criptografar)
            shutil.copy2(str(db_path), str(temp_plain))

            encrypted_path = SecurityVault.criptografar_arquivo(temp_plain.as_posix(), fernet_key.encode("utf-8"))
            temp_plain.unlink(missing_ok=True)

            BackupEngine._cleanup_old_backups(backup_dir)
            return encrypted_path
        except Exception as e:
            print(f"Erro no backup: {e}")
            if temp_plain.exists():
                temp_plain.unlink(missing_ok=True)
            return False
