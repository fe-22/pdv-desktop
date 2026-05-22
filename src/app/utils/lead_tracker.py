import sqlite3
from datetime import datetime

from app.core.config import settings


class LeadTracker:
    @staticmethod
    def _ensure_table(cursor):
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS trial_leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp DATETIME NOT NULL,
                login TEXT,
                display_name TEXT,
                company_name TEXT,
                phone TEXT,
                email TEXT,
                source TEXT,
                outcome TEXT,
                detail TEXT
            )
            """
        )

    @staticmethod
    def _find_client_contact(cursor, login: str):
        try:
            cursor.execute(
                """
                SELECT razao_social, telefone, email
                FROM clients
                WHERE lower(login) = lower(?)
                LIMIT 1
                """,
                (login,),
            )
            return cursor.fetchone()
        except Exception:
            return None

    @staticmethod
    def register_event(
        *,
        login: str,
        display_name: str = "",
        source: str = "login",
        outcome: str = "success",
        detail: str = "",
    ):
        try:
            conn = sqlite3.connect(settings.db_file_path)
            cur = conn.cursor()
            LeadTracker._ensure_table(cur)

            company_name = ""
            phone = ""
            email = ""
            contact = LeadTracker._find_client_contact(cur, login)
            if contact:
                company_name = contact[0] or ""
                phone = contact[1] or ""
                email = contact[2] or ""

            cur.execute(
                """
                INSERT INTO trial_leads (
                    timestamp, login, display_name, company_name, phone, email, source, outcome, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    login,
                    display_name,
                    company_name,
                    phone,
                    email,
                    source,
                    outcome,
                    detail,
                ),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"⚠️ Falha ao registrar lead: {e}")

    @staticmethod
    def register_manual_lead(
        *,
        display_name: str,
        company_name: str,
        phone: str,
        email: str,
        source: str = "prelogin_form",
        outcome: str = "captured",
        detail: str = "",
    ):
        try:
            conn = sqlite3.connect(settings.db_file_path)
            cur = conn.cursor()
            LeadTracker._ensure_table(cur)
            cur.execute(
                """
                INSERT INTO trial_leads (
                    timestamp, login, display_name, company_name, phone, email, source, outcome, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "prelogin_lead",
                    display_name,
                    company_name,
                    phone,
                    email,
                    source,
                    outcome,
                    detail,
                ),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"⚠️ Falha ao registrar lead manual: {e}")
