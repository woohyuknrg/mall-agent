from pydantic import BaseModel, Field


class Product(BaseModel):
    sku: str
    name: str
    brand: str
    category: str = "laptop"
    price: int = Field(ge=0, description="Price in CNY")
    stock: int = Field(ge=0)
    summary: str = ""
    highlights: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    color: str = ""
    memory_size: str = ""
    screen_size: str = ""
    network: str = ""
    memory_gb: int = Field(default=0, ge=0)
    gpu: str = ""
    cpu: str = ""
    storage: str = ""
    screen_inches: float = Field(default=0, ge=0)
    weight_kg: float = Field(default=0, ge=0)
    battery_hours: float = Field(default=0, ge=0)
    tags: list[str] = Field(default_factory=list)
