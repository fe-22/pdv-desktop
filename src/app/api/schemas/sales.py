from pydantic import BaseModel, Field


class SaleItemIn(BaseModel):
    product_id: int
    qty: int = Field(gt=0)
    size: str | None = None
    color: str | None = None
    product_name: str | None = Field(default=None, max_length=200)
    unit_price: float | None = Field(default=None, ge=0.0)


class SaleCreate(BaseModel):
    items: list[SaleItemIn]
    payment_method: str = "cash"
    installments: int = Field(default=1, ge=1, le=60)
    interest_rate: float = Field(default=0.0, ge=0.0, le=100.0)


class SaleItemExchange(BaseModel):
    new_product_id: int
    qty: int = Field(gt=0)
    size: str | None = None
    color: str | None = None
    reason: str = Field(default="Troca de mercadoria", max_length=200)


class SaleCreated(BaseModel):
    id: int
