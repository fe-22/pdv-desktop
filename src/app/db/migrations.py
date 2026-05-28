import sqlite3
import os

from app.core.config import legacy_db_candidates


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
        
        conn = sqlite3.connect(abs_path)
        cursor = conn.cursor()
        
        # 1. Garante Tabelas Essenciais (INCLUINDO stock_moves)
        cursor.execute("CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        cursor.execute("CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT)")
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
            ("people", "is_manager", "INTEGER NOT NULL DEFAULT 0"),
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

        def migrate_legacy_db(legacy_path):
            legacy_abs = os.path.abspath(str(legacy_path))
            if not os.path.exists(legacy_abs) or legacy_abs == abs_path:
                return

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
