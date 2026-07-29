import sqlite3
import os

from app.core.config import legacy_db_candidates
from app.db.clients_schema import CLIENT_COLUMNS, ensure_clients_schema


def _safe_print(message):
    try:
        print(message)
    except UnicodeEncodeError:
        print(str(message).encode("ascii", "replace").decode("ascii"))


class MigrationEngine:
    @staticmethod
    def check_and_migrate(db_path):
        # Garante o caminho absoluto
        abs_path = os.path.abspath(db_path)
        _safe_print(f"🔍 Auditando banco de dados em: {abs_path}")

        ensure_clients_schema(abs_path)
        
        conn = sqlite3.connect(abs_path)
        cursor = conn.cursor()
        
        # 1. Garante Tabelas Essenciais (INCLUINDO stock_moves)
        cursor.execute("CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        cursor.execute("CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        cursor.execute("CREATE TABLE IF NOT EXISTS suppliers (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        cursor.execute("CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY, name TEXT)")
        cursor.execute("CREATE TABLE IF NOT EXISTS db_version (version INTEGER)")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_type TEXT NOT NULL DEFAULT 'Cliente',
                name TEXT NOT NULL,
                phone TEXT,
                email TEXT,
                document TEXT,
                credit_limit REAL NOT NULL DEFAULT 0,
                employee_role TEXT NOT NULL DEFAULT '',
                is_manager INTEGER NOT NULL DEFAULT 0
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS customer_purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER,
                customer_id INTEGER,
                customer_name TEXT,
                product_id INTEGER,
                product_name TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                total_value REAL NOT NULL DEFAULT 0,
                purchased_at TEXT NOT NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS financial_receivables (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER,
                customer_id INTEGER,
                customer_name TEXT NOT NULL,
                installment_no INTEGER NOT NULL DEFAULT 1,
                installment_count INTEGER NOT NULL DEFAULT 1,
                due_date TEXT NOT NULL,
                amount REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'open',
                payment_method TEXT NOT NULL DEFAULT 'carne',
                notes TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT,
                approved_by_manager_id TEXT,
                approved_by_manager_name TEXT,
                approval_reason TEXT,
                approved_at TEXT,
                paid_amount REAL NOT NULL DEFAULT 0,
                remaining_amount REAL,
                paid_by TEXT
            )
        """)
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_financial_receivables_sale_installment
            ON financial_receivables (sale_id, installment_no)
            WHERE sale_id IS NOT NULL
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS reseller_consignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reseller_id INTEGER NOT NULL,
                reseller_name TEXT NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                product_sku TEXT,
                grade TEXT,
                qty INTEGER NOT NULL DEFAULT 0,
                unit_price REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Em consignação',
                notes TEXT,
                created_at TEXT NOT NULL,
                closed_at TEXT,
                final_customer_id INTEGER,
                final_customer_name TEXT,
                final_customer_phone TEXT,
                sold_at TEXT
            )
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_reseller_consignments_reseller_status
            ON reseller_consignments (reseller_id, status)
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS delivery_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL UNIQUE,
                sale_code TEXT,
                customer_id INTEGER,
                customer_name TEXT NOT NULL,
                customer_phone TEXT,
                delivery_address TEXT NOT NULL,
                delivery_reference TEXT,
                carrier TEXT,
                freight_value REAL NOT NULL DEFAULT 0,
                delivery_status TEXT NOT NULL DEFAULT 'Aguardando separacao',
                tracking_code TEXT,
                package_count INTEGER NOT NULL DEFAULT 1,
                notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_delivery_orders_status
            ON delivery_orders (delivery_status, created_at)
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cash_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opened_at TEXT NOT NULL,
                opened_by TEXT,
                opening_cash REAL NOT NULL DEFAULT 0,
                cash_sales_total REAL NOT NULL DEFAULT 0,
                closed_at TEXT,
                closing_cash REAL,
                expected_cash REAL,
                diff_value REAL,
                manager_id TEXT
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cash_movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                type TEXT NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                reason TEXT,
                timestamp TEXT NOT NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS return_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                sale_item_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                qty INTEGER NOT NULL,
                value REAL NOT NULL DEFAULT 0,
                credit_id INTEGER,
                created_at TEXT NOT NULL,
                return_method TEXT NOT NULL DEFAULT 'credit',
                reason TEXT
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS beauty_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                category TEXT,
                amount REAL NOT NULL DEFAULT 0,
                paid_at TEXT NOT NULL,
                notes TEXT,
                owner_login TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sale_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                qty INTEGER NOT NULL,
                unit_price REAL DEFAULT 0,
                size TEXT,
                color TEXT,
                FOREIGN KEY(sale_id) REFERENCES sales(id),
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
        """)
        
        # Criação da tabela que faltava: stock_moves
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stock_moves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                delta INTEGER NOT NULL,
                reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
        """)
        conn.commit()

        # 2. LISTA DE COLUNAS OBRIGATÓRIAS
        # Formato: (Tabela, Coluna, Tipo/Default)
        required_columns = [
            ("products", "name", "TEXT DEFAULT 'Novo Produto'"),
            ("products", "sku", "TEXT"),
            ("products", "price", "REAL DEFAULT 0"),
            ("products", "cost_price", "REAL DEFAULT 0"),
            ("products", "stock_qty", "REAL DEFAULT 0"),
            ("products", "min_stock", "REAL DEFAULT 0"),
            ("products", "type", "TEXT DEFAULT 'product'"),
            ("products", "ncm_code", "TEXT"),
            ("products", "ipi_rate", "REAL DEFAULT 0"),
            ("products", "icms_rate", "REAL DEFAULT 0"),
            ("products", "photo_path", "TEXT"),
            ("products", "category", "TEXT"),
            ("products", "brand", "TEXT"),
            ("products", "collection", "TEXT"),
            ("products", "attributes", "TEXT"),
            ("products", "grade", "TEXT"),
            ("products", "color", "TEXT"),
            ("products", "has_grade", "INTEGER NOT NULL DEFAULT 0"),
            ("products", "size_qty_map", "TEXT"),
            ("products", "color_qty_map", "TEXT"),
            ("products", "barcode", "TEXT"),
            ("products", "owner_login", "TEXT"),
            
            ("sales", "total", "REAL DEFAULT 0"),
            ("sales", "created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
            ("sales", "branch_id", "INTEGER DEFAULT 1"),
            ("sales", "payment_method", "TEXT DEFAULT 'DINHEIRO'"),
            ("sales", "owner_login", "TEXT"),
            ("sales", "total_value", "REAL DEFAULT 0"),
            ("sales", "timestamp", "TEXT"),

            ("sale_items", "size", "TEXT"),
            ("sale_items", "color", "TEXT"),
            ("sale_items", "unit_price", "REAL DEFAULT 0"),
            ("sale_items", "product_name", "TEXT"),
            ("people", "credit_limit", "REAL NOT NULL DEFAULT 0"),
            ("people", "employee_role", "TEXT NOT NULL DEFAULT ''"),
            ("people", "is_manager", "INTEGER NOT NULL DEFAULT 0"),
            ("financial_receivables", "approved_by_manager_id", "TEXT"),
            ("financial_receivables", "approved_by_manager_name", "TEXT"),
            ("financial_receivables", "approval_reason", "TEXT"),
            ("financial_receivables", "approved_at", "TEXT"),
            ("financial_receivables", "paid_amount", "REAL NOT NULL DEFAULT 0"),
            ("financial_receivables", "remaining_amount", "REAL"),
            ("financial_receivables", "paid_by", "TEXT"),
            ("return_records", "return_method", "TEXT NOT NULL DEFAULT 'credit'"),
            ("return_records", "reason", "TEXT"),
            ("reseller_consignments", "grade", "TEXT"),
            ("reseller_consignments", "final_customer_id", "INTEGER"),
            ("reseller_consignments", "final_customer_name", "TEXT"),
            ("reseller_consignments", "final_customer_phone", "TEXT"),
            ("reseller_consignments", "sold_at", "TEXT"),
            ("delivery_orders", "sale_id", "INTEGER"),
            ("delivery_orders", "sale_code", "TEXT"),
            ("delivery_orders", "customer_id", "INTEGER"),
            ("delivery_orders", "customer_name", "TEXT NOT NULL DEFAULT 'Cliente'"),
            ("delivery_orders", "customer_phone", "TEXT"),
            ("delivery_orders", "delivery_address", "TEXT NOT NULL DEFAULT ''"),
            ("delivery_orders", "delivery_reference", "TEXT"),
            ("delivery_orders", "carrier", "TEXT"),
            ("delivery_orders", "freight_value", "REAL NOT NULL DEFAULT 0"),
            ("delivery_orders", "delivery_status", "TEXT NOT NULL DEFAULT 'Aguardando separacao'"),
            ("delivery_orders", "tracking_code", "TEXT"),
            ("delivery_orders", "package_count", "INTEGER NOT NULL DEFAULT 1"),
            ("delivery_orders", "notes", "TEXT"),
            ("delivery_orders", "created_at", "TEXT NOT NULL DEFAULT ''"),
            ("delivery_orders", "updated_at", "TEXT"),
            ("suppliers", "name", "TEXT"),
            ("suppliers", "document", "TEXT"),
            ("suppliers", "phone", "TEXT"),
            ("suppliers", "email", "TEXT"),
            ("suppliers", "address", "TEXT"),
            ("beauty_payments", "description", "TEXT"),
            ("beauty_payments", "category", "TEXT"),
            ("beauty_payments", "amount", "REAL NOT NULL DEFAULT 0"),
            ("beauty_payments", "paid_at", "TEXT"),
            ("beauty_payments", "notes", "TEXT"),
            ("beauty_payments", "owner_login", "TEXT"),
            ("beauty_payments", "created_at", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"),
        ]

        _safe_print("🛠️ Iniciando verificação coluna-por-coluna...")
        
        for table, col, definition in required_columns:
            try:
                # Tenta ler a coluna
                cursor.execute(f"SELECT {col} FROM {table} LIMIT 1")
            except sqlite3.OperationalError:
                # Se falhar, cria a coluna
                _safe_print(f"   ⚠️ Coluna '{col}' ausente em '{table}'. Criando...")
                try:
                    cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")
                    conn.commit()
                    _safe_print(f"   ✅ Coluna '{col}' criada com sucesso!")
                except Exception as e:
                    _safe_print(f"   ❌ Erro ao criar '{col}': {e}")

        try:
            cursor.execute(
                """
                UPDATE people
                   SET employee_role = CASE
                        WHEN person_type = 'Funcionário' AND COALESCE(is_manager, 0) = 1 THEN 'Gerente'
                        WHEN person_type = 'Funcionário' AND TRIM(COALESCE(employee_role, '')) = '' THEN 'Caixa'
                        ELSE COALESCE(employee_role, '')
                   END
                """
            )
            cursor.execute(
                """
                UPDATE sale_items
                   SET unit_price = COALESCE((
                        SELECT price
                          FROM products
                         WHERE products.id = sale_items.product_id
                   ), 0)
                 WHERE COALESCE(unit_price, 0) = 0
                """
            )
            cursor.execute(
                """
                UPDATE sales
                   SET total = COALESCE((
                        SELECT SUM(si.qty * COALESCE(NULLIF(si.unit_price, 0), p.price, 0))
                          FROM sale_items si
                          LEFT JOIN products p ON p.id = si.product_id
                         WHERE si.sale_id = sales.id
                   ), 0)
                 WHERE COALESCE(total, 0) = 0
                """
            )
            conn.commit()
        except Exception as e:
            _safe_print(f"   ⚠️ Não foi possível recalcular totais históricos: {e}")

        # 3. Migra dados legados que ainda ficaram em bancos antigos para o banco oficial.
        def quote_identifier(name):
            return '"' + str(name).replace('"', '""') + '"'

        def target_has_table(table_name):
            row = cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,),
            ).fetchone()
            return row is not None

        def table_columns(connection, table_name):
            rows = connection.execute(f"PRAGMA table_info({quote_identifier(table_name)})").fetchall()
            return [str(row[1]) for row in rows]

        def ensure_target_table_from_legacy(legacy_connection, table_name):
            if target_has_table(table_name):
                return True
            row = legacy_connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,),
            ).fetchone()
            if not row or not row[0]:
                return False
            cursor.execute(row[0])
            conn.commit()
            return True

        def merge_clients_from_legacy(legacy_connection, update_existing=False):
            if not ensure_target_table_from_legacy(legacy_connection, "clients"):
                return 0

            legacy_cols = set(table_columns(legacy_connection, "clients"))
            target_cols = set(table_columns(conn, "clients"))
            common_cols = [
                col
                for col in CLIENT_COLUMNS
                if col != "id" and col in legacy_cols and col in target_cols
            ]
            if "login" not in common_cols:
                return 0

            quoted_cols = ", ".join(quote_identifier(col) for col in common_cols)
            rows = legacy_connection.execute(
                f"""
                SELECT {quoted_cols}
                  FROM clients
                 WHERE login IS NOT NULL AND trim(login) <> ''
                """
            ).fetchall()
            if not rows:
                return 0

            login_index = common_cols.index("login")
            changed = 0
            for row in rows:
                login = str(row[login_index] or "").strip()
                if not login:
                    continue

                existing = cursor.execute(
                    "SELECT id FROM clients WHERE lower(trim(login)) = lower(trim(?))",
                    (login,),
                ).fetchone()
                values = list(row)
                values[login_index] = login

                if existing:
                    if not update_existing:
                        continue
                    update_cols = [col for col in common_cols if col != "login"]
                    if not update_cols:
                        continue
                    assignments = ", ".join(
                        f"{quote_identifier(col)}=?" for col in update_cols
                    )
                    update_values = [
                        values[common_cols.index(col)] for col in update_cols
                    ]
                    update_values.append(existing[0])
                    cursor.execute(
                        f"UPDATE clients SET {assignments} WHERE id=?",
                        update_values,
                    )
                else:
                    placeholders = ", ".join("?" for _ in common_cols)
                    cursor.execute(
                        f"INSERT INTO clients ({quoted_cols}) VALUES ({placeholders})",
                        values,
                    )
                changed += 1

            conn.commit()
            return changed

        def migrate_legacy_db(legacy_path):
            legacy_abs = os.path.abspath(str(legacy_path))
            if not os.path.exists(legacy_abs) or legacy_abs == abs_path:
                return

            normalized_legacy = legacy_abs.replace("\\", "/").lower()
            update_seed_clients = normalized_legacy.endswith("/seed/storage.db")
            legacy = None
            migrated_tables = 0
            try:
                legacy = sqlite3.connect(legacy_abs)
                legacy_tables = [
                    row[0]
                    for row in legacy.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name <> 'sqlite_sequence'"
                    ).fetchall()
                ]
                for table_name in legacy_tables:
                    try:
                        if table_name == "clients":
                            merged_clients = merge_clients_from_legacy(
                                legacy,
                                update_existing=update_seed_clients,
                            )
                            if merged_clients:
                                migrated_tables += 1
                            continue
                        if not ensure_target_table_from_legacy(legacy, table_name):
                            continue
                        legacy_cols = table_columns(legacy, table_name)
                        target_cols = table_columns(conn, table_name)
                        common_cols = [col for col in legacy_cols if col in target_cols]
                        if not common_cols:
                            continue

                        quoted_cols = ", ".join(quote_identifier(col) for col in common_cols)
                        placeholders = ", ".join("?" for _ in common_cols)
                        rows = legacy.execute(
                            f"SELECT {quoted_cols} FROM {quote_identifier(table_name)}"
                        ).fetchall()
                        if not rows:
                            continue
                        cursor.executemany(
                            f"INSERT OR IGNORE INTO {quote_identifier(table_name)} ({quoted_cols}) VALUES ({placeholders})",
                            rows,
                        )
                        conn.commit()
                        migrated_tables += 1
                    except Exception as e:
                        _safe_print(f"   ⚠️ Não foi possível migrar a tabela legada '{table_name}': {e}")
                if migrated_tables:
                    _safe_print(f"   ✅ Dados legados importados de: {legacy_abs}")
            except Exception as e:
                _safe_print(f"   ⚠️ Não foi possível migrar dados legados de {legacy_abs}: {e}")
            finally:
                if legacy is not None:
                    legacy.close()

        legacy_paths = [os.path.join(os.path.dirname(abs_path), "test.db")]
        legacy_paths.extend(str(path) for path in legacy_db_candidates())
        seen_legacy_paths = set()
        for legacy_path in legacy_paths:
            legacy_abs = os.path.abspath(str(legacy_path))
            if legacy_abs in seen_legacy_paths:
                continue
            seen_legacy_paths.add(legacy_abs)
            migrate_legacy_db(legacy_abs)

        conn.close()
        _safe_print("✅ Auditoria concluída. O banco está sincronizado.")
