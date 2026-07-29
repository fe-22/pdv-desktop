import httpx
from app.core.auth import current_session

class ApiClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        # Usando um Client persistente para melhor performance nas requisições
        self.client = httpx.Client(base_url=self.base_url, timeout=10.0)

    def close(self):
        """Fecha a conexão do cliente."""
        self.client.close()

    def _auth_headers(self) -> dict:
        login = str(getattr(current_session, "user_name", "") or "").strip()
        return {"X-Client-Login": login} if login else {}

    # -------- health --------
    def health(self) -> dict:
        r = self.client.get("/health", timeout=2.0)
        r.raise_for_status()
        return r.json()

    # -------- products --------
    def list_products(self) -> list[dict]:
        r = self.client.get("/products", timeout=5.0, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def create_product(self, name: str, sku: str | None = None, price: float = 0.0, 
                       cost_price: float = 0.0, stock_qty: float = 0.0, 
                       min_stock: float = 0.0, product_type: str | None = None,
                       type: str | None = None,
                       ncm_code: str | None = None, ipi_rate: float = 0.0,
                       photo_path: str | None = None,
                       icms_rate: float = 0.0,
                       category: str | None = None,
                       brand: str | None = None,
                       collection: str | None = None,
                       attributes: str | None = None,
                       grade: str | None = None,
                       color: str | None = None,
                       has_grade: bool = False,
                       size_qty_map: str | None = None,
                       color_qty_map: str | None = None,
                       barcode: str | None = None) -> dict:
        """Cria um produto enviando todos os novos campos fiscais e de estoque."""
        data = {
            "name": name,
            "sku": sku,
            "price": price,
            "cost_price": cost_price,
            "stock_qty": stock_qty,
            "min_stock": min_stock,
            "type": type or product_type or "product",
            "ncm_code": ncm_code,
            "ipi_rate": ipi_rate,
            "photo_path": photo_path,
            "icms_rate": icms_rate,
            "category": category,
            "brand": brand,
            "collection": collection,
            "attributes": attributes,
            "grade": grade,
            "color": color,
            "has_grade": bool(has_grade),
            "size_qty_map": size_qty_map,
            "color_qty_map": color_qty_map,
            "barcode": barcode,
        }
        r = self.client.post("/products", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def update_product(self, product_id: int, **kwargs) -> dict:
        """
        Atualiza um produto. Aceita argumentos dinâmicos (nome, sku, preco, etc).
        Ex: client.update_product(1, price=50.0, stock_qty=10)
        """
        r = self.client.put(f"/products/{product_id}", json=kwargs, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def delete_product(self, product_id: int) -> None:
        r = self.client.delete(f"/products/{product_id}", headers=self._auth_headers())
        r.raise_for_status()

    def adjust_stock(self, product_id: int, delta: int, reason: str, grade: str | None = None) -> dict:
        payload = {"delta": int(delta), "reason": reason}
        if grade:
            payload["grade"] = grade
        r = self.client.post(
            f"/products/{product_id}/stock",
            json=payload,
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    # -------- sales --------
    def create_sale(
        self,
        items: list[dict],
        payment_method: str = "cash",
        installments: int = 1,
        interest_rate: float = 0.0,
    ) -> dict:
        r = self.client.post(
            "/sales",
            json={
                "items": items,
                "payment_method": payment_method,
                "installments": int(installments),
                "interest_rate": float(interest_rate),
            },
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    def list_sales(self) -> list[dict]:
        """Recupera o histórico de vendas."""
        try:
            r = self.client.get("/sales", headers=self._auth_headers())
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 405:
                print("⚠️ Erro 405: Rota /sales não aceita GET. Verifique o router no backend.")
            return []

    def delete_sale(self, sale_id: int) -> dict:
        r = self.client.delete(f"/sales/{int(sale_id)}", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def exchange_sale_item(
        self,
        sale_id: int,
        sale_item_id: int,
        new_product_id: int,
        qty: int,
        size: str | None = None,
        color: str | None = None,
        reason: str = "Troca de mercadoria",
    ) -> dict:
        r = self.client.post(
            f"/sales/{int(sale_id)}/items/{int(sale_item_id)}/exchange",
            json={
                "new_product_id": int(new_product_id),
                "qty": int(qty),
                "size": size or None,
                "color": color or None,
                "reason": reason,
            },
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    # -------- reports --------
    def reports_summary(self) -> dict:
        r = self.client.get("/reports/summary")
        r.raise_for_status()
        return r.json()

    def reports_stock_moves_7d(self) -> dict:
        r = self.client.get("/reports/stock_moves_7d")
        r.raise_for_status()
        return r.json()

    def reports_stock_moves_range(self, start: str, end: str) -> dict:
        r = self.client.get("/reports/stock_moves_range", params={"start": start, "end": end})
        r.raise_for_status()
        return r.json()

    def reports_sales_rotation(self, days: int = 30) -> dict:
        r = self.client.get("/reports/sales_rotation", params={"days": int(days)})
        r.raise_for_status()
        return r.json()

    def reports_home_metrics(self) -> dict:
        r = self.client.get("/reports/home_metrics")
        r.raise_for_status()
        return r.json()

    # -------- suppliers --------
    def list_suppliers(self) -> list[dict]:
        r = self.client.get("/suppliers")
        r.raise_for_status()
        return r.json()

    def create_supplier(self, name: str, document: str | None = None, 
                        phone: str | None = None, email: str | None = None) -> dict:
        r = self.client.post(
            "/suppliers",
            json={"name": name, "document": document, "phone": phone, "email": email}
        )
        r.raise_for_status()
        return r.json()

    def update_supplier(self, supplier_id: int, **kwargs) -> dict:
        r = self.client.put(f"/suppliers/{supplier_id}", json=kwargs)
        r.raise_for_status()
        return r.json()

    def delete_supplier(self, supplier_id: int) -> dict:
        r = self.client.delete(f"/suppliers/{supplier_id}")
        r.raise_for_status()
        return r.json()

    # -------- beauty salon --------
    def list_beauty_professionals(self) -> list[dict]:
        r = self.client.get("/beauty/professionals", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def create_beauty_professional(self, data: dict) -> dict:
        r = self.client.post("/beauty/professionals", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def update_beauty_professional(self, professional_id: int, data: dict) -> dict:
        r = self.client.put(f"/beauty/professionals/{professional_id}", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def delete_beauty_professional(self, professional_id: int) -> dict:
        r = self.client.delete(f"/beauty/professionals/{professional_id}", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def list_beauty_services(self) -> list[dict]:
        r = self.client.get("/beauty/services", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def create_beauty_service(self, data: dict) -> dict:
        r = self.client.post("/beauty/services", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def update_beauty_service(self, service_id: int, data: dict) -> dict:
        r = self.client.put(f"/beauty/services/{service_id}", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def delete_beauty_service(self, service_id: int) -> dict:
        r = self.client.delete(f"/beauty/services/{service_id}", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def list_beauty_payments(self, start_date: str | None = None, end_date: str | None = None) -> list[dict]:
        params = {}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        r = self.client.get("/beauty/payments", params=params, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def create_beauty_payment(self, data: dict) -> dict:
        r = self.client.post("/beauty/payments", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def delete_beauty_payment(self, payment_id: int) -> dict:
        r = self.client.delete(f"/beauty/payments/{payment_id}", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def list_beauty_appointments(self, appointment_date: str) -> list[dict]:
        r = self.client.get(
            "/beauty/appointments",
            params={"appointment_date": appointment_date},
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    def list_beauty_appointments_range(self, start_date: str, end_date: str) -> list[dict]:
        r = self.client.get(
            "/beauty/appointments",
            params={"start_date": start_date, "end_date": end_date},
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    def create_beauty_appointment(self, data: dict) -> dict:
        r = self.client.post("/beauty/appointments", json=data, headers=self._auth_headers())
        r.raise_for_status()
        return r.json()

    def update_beauty_appointment_status(self, appointment_id: int, status: str) -> dict:
        r = self.client.patch(
            f"/beauty/appointments/{appointment_id}/status",
            json={"status": status},
            headers=self._auth_headers(),
        )
        r.raise_for_status()
        return r.json()

    def delete_beauty_appointment(self, appointment_id: int) -> dict:
        r = self.client.delete(f"/beauty/appointments/{appointment_id}", headers=self._auth_headers())
        r.raise_for_status()
        return r.json()
