from pydantic import BaseModel, Field


class Product(BaseModel):
    sku: str
    name: str
    category: str = "laptop"
    price: int = Field(ge=0, description="Price in CNY")
    stock: int = Field(ge=0)
    summary: str = ""
    highlights: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    weight_kg: float = Field(default=0, ge=0)
