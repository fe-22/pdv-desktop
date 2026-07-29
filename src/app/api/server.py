from fastapi import FastAPI, APIRouter, Request
from fastapi.middleware.cors import CORSMiddleware
from app.db.base import Base, engine
from app.core.config import settings
import sqlite3
from datetime import datetime

# Função Mágica: Cria rotas vazias se o arquivo falhar (Mantendo sua lógica original)
def create_dummy_router(name):
    router = APIRouter()
    @router.get("")
    def dummy_list(): return []
    @router.get("/")
    def dummy_list_slash(): return []
    print(f"[WARN] Rota de emergencia criada para: {name}")
    return router

def create_app() -> FastAPI:
    app = FastAPI(title="FTHEC ERP Enterprise API", version="3.0.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.on_event("startup")
    async def startup():
        print(">>> [SERVIDOR] Banco OK")
        # Tentativa de criar tabelas na nuvem se não existirem
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        except Exception as e:
            print(f"[WARN] Aviso no startup do banco: {e}")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/fthec/sync")
    async def receive_fthec_sync(request: Request):
        try:
            data = await request.json()
            unit_id = data.get("unit_id")
            total_sales = data.get("total_sales", 0.0)
            
            conn = sqlite3.connect(settings.db_file_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sales (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    total REAL DEFAULT 0,
                    total_value REAL DEFAULT 0,
                    payment_method TEXT,
                    created_at TEXT,
                    timestamp TEXT
                )
            """)
            cursor.execute("PRAGMA table_info(sales)")
            sales_cols = {row[1] for row in cursor.fetchall()}
            for col, definition in {
                "total": "REAL DEFAULT 0",
                "total_value": "REAL DEFAULT 0",
                "payment_method": "TEXT",
                "created_at": "TEXT",
                "timestamp": "TEXT",
            }.items():
                if col not in sales_cols:
                    cursor.execute(f"ALTER TABLE sales ADD COLUMN {col} {definition}")
            
            now_iso = datetime.now().isoformat()
            cursor.execute("""
                INSERT INTO sales (total, total_value, payment_method, created_at, timestamp)
                VALUES (?, ?, ?, ?, ?)
            """, (total_sales, total_sales, f"FTHEC_SYNC_FROM_{unit_id}", now_iso, now_iso))
            
            conn.commit()
            conn.close()
            
            print(f"[FTHEC SYNC] Dados recebidos da Unidade {unit_id}: R$ {total_sales}")
            return {"status": "success", "message": "Dados integrados ao hub FTHEC"}
        except Exception as e:
            print(f"[ERRO] [FTHEC SYNC] Falha na sincronizacao: {e}")
            return {"status": "error", "detail": str(e)}

    # --- IMPORTAÇÃO DE ROTAS ORIGINAIS ---
    
    # 1. Produtos
    try:
        from app.api.routers.products import router as products_router
        app.include_router(products_router)
    except Exception as e:
        print(f"[ERRO] Erro Produtos: {e}")
        app.include_router(create_dummy_router("products"), prefix="/products")

    # 2. Vendas
    try:
        from app.api.routers.sales import router as sales_router
        app.include_router(sales_router)
    except Exception as e:
        print(f"[ERRO] Erro Vendas: {e}")
        app.include_router(create_dummy_router("sales"), prefix="/sales")

    # 3. Fornecedores
    try:
        from app.api.routers.suppliers import router as suppliers_router
        app.include_router(suppliers_router)
    except Exception as e:
        print(f"[ERRO] Erro Fornecedores: {e}")
        app.include_router(create_dummy_router("suppliers"), prefix="/suppliers")

    # 4. Relatórios / Dashboard
    try:
        from app.api.routers import reports
        r = getattr(reports, "router", getattr(reports, "reports_router", None))
        if r:
            app.include_router(r)
            print("[OK] Rota de Relatorios (Dashboard) carregada!")
        else:
            raise ImportError("Não foi encontrado o objeto 'router' dentro de reports.py")
    except Exception as e:
        print(f"[ERRO] Erro Relatorios: {e}")
        app.include_router(create_dummy_router("reports"), prefix="/reports")

    # 5. Salão de beleza / cabeleireiro
    try:
        from app.api.routers.beauty import router as beauty_router
        app.include_router(beauty_router)
        print("[OK] Rota Salao carregada!")
    except Exception as e:
        print(f"[ERRO] Erro Salao: {e}")
        app.include_router(create_dummy_router("beauty"), prefix="/beauty")

    @app.get("/")
    def root(): return {"status": "online", "server": "FTHEC ERP Enterprise Hub"}

    return app

# Cria a instância global que o main.py procura
app = create_app()
