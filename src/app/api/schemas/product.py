from pydantic import BaseModel, Field


class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sku: str | None = Field(default=None, max_length=60)
    price: float = 0.0
    cost_price: float = 0.0
    stock_qty: int = 0
    min_stock: int = 0
    type: str = Field(default="product", max_length=80)
    ncm_code: str | None = Field(default=None, max_length=20)
    ipi_rate: float = 0.0
    icms_rate: float = 0.0
    photo_path: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=120)
    brand: str | None = Field(default=None, max_length=120)
    collection: str | None = Field(default=None, max_length=120)
    attributes: str | None = None
    grade: str | None = Field(default=None, max_length=120)
    color: str | None = Field(default=None, max_length=60)
    has_grade: bool = False
    size_qty_map: str | None = None
    color_qty_map: str | None = None
    barcode: str | None = Field(default=None, max_length=60)


class ProductCreate(ProductBase):
    pass


class ProductUpdate(ProductBase):
    pass


class ProductRead(ProductBase):
    id: int

    class Config:
        from_attributes = True


class StockAdjust(BaseModel):
    delta: int
    reason: str = Field(default="Ajuste", max_length=200)
    grade: str | None = Field(default=None, max_length=120)
