from fastapi import APIRouter, HTTPException

from mall_service.models.product import Product
from mall_service.repositories import product_repository

api_router = APIRouter()


@api_router.get("/health", tags=["system"])
def health_check() -> dict[str, str | int]:
    return {
        "status": "ok",
        "service": "mall-service",
        "product_count": len(product_repository.list_all()),
    }


@api_router.get("/products", response_model=list[Product], tags=["products"])
def list_products(
    max_price: int | None = None,
    min_price: int | None = None,
    keyword: str = "",
    use_case: str = "",
    in_stock_only: bool = False,
) -> list[Product]:
    products = product_repository.list_all()
    if max_price is not None:
        products = [product for product in products if product.price <= max_price]
    if min_price is not None:
        products = [product for product in products if product.price >= min_price]
    if keyword:
        normalized_keyword = keyword.strip().lower()
        products = [
            product
            for product in products
            if normalized_keyword
            in " ".join(
                [product.name, product.summary, *product.highlights, *product.use_cases]
            ).lower()
        ]
    if use_case.strip():
        normalized_use_case = use_case.strip().lower()
        products = [
            product
            for product in products
            if normalized_use_case
            in " ".join([*product.use_cases, product.summary]).lower()
        ]
    if in_stock_only:
        products = [product for product in products if product.stock > 0]
    return products


@api_router.get("/products/{sku}", response_model=Product, tags=["products"])
def get_product(sku: str) -> Product:
    product = product_repository.get(sku)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product
