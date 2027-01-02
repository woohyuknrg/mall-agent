from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from mall_service.models.category import CategoryAttributesResponse, CategorySummary
from mall_service.models.product import Product
from mall_service.repositories import category_repository, product_repository

api_router = APIRouter()


@api_router.get("/health", tags=["system"])
def health_check() -> dict[str, str | int]:
    return {
        "status": "ok",
        "service": "mall-service",
        "product_count": len(product_repository.list_all()),
    }


@api_router.get("/categories", response_model=list[CategorySummary], tags=["categories"])
def list_categories() -> list[CategorySummary]:
    return category_repository.list_categories()


@api_router.get(
    "/categories/{category_id}/attributes",
    response_model=CategoryAttributesResponse,
    tags=["categories"],
)
def get_category_attributes(category_id: str) -> CategoryAttributesResponse:
    attributes = category_repository.get_attributes(category_id)
    if attributes is None:
        raise HTTPException(status_code=404, detail="类目不存在")
    return attributes


@api_router.get("/products", response_model=list[Product], tags=["products"])
def list_products(
    max_price: int | None = None,
    min_memory_gb: int | None = None,
    max_weight_kg: float | None = None,
    min_price: int | None = None,
    keyword: str = "",
    tags: Annotated[list[str] | None, Query()] = None,
    use_case: str = "",
    brand: str = "",
    category: str = "",
    color: str = "",
    memory_size: str = "",
    in_stock_only: bool = False,
) -> list[Product]:
    products = product_repository.list_all()
    if category.strip():
        resolved = category_repository.resolve_category(category)
        normalized_category = resolved.id if resolved else category.strip().lower()
        products = [product for product in products if product.category == normalized_category]
    if max_price is not None:
        products = [product for product in products if product.price <= max_price]
    if min_memory_gb is not None:
        products = [product for product in products if product.memory_gb >= min_memory_gb]
    if max_weight_kg is not None:
        products = [product for product in products if product.weight_kg <= max_weight_kg]
    if min_price is not None:
        products = [product for product in products if product.price >= min_price]
    if keyword:
        normalized_keyword = keyword.strip().lower()
        products = [
            product
            for product in products
            if normalized_keyword
            in " ".join(
                [
                    product.name,
                    product.brand,
                    product.summary,
                    product.cpu,
                    product.gpu,
                    product.storage,
                    *product.highlights,
                    *product.use_cases,
                    *product.tags,
                ]
            ).lower()
        ]
    if tags:
        normalized_tags = [tag.strip().lower() for tag in tags if tag.strip()]
        if normalized_tags:
            products = [
                product
                for product in products
                if all(tag in {item.lower() for item in product.tags} for tag in normalized_tags)
            ]
    if use_case.strip():
        normalized_use_case = use_case.strip().lower()
        products = [
            product
            for product in products
            if normalized_use_case
            in " ".join([*product.use_cases, product.summary]).lower()
        ]
    if brand.strip():
        normalized_brand = brand.strip().lower()
        products = [
            product for product in products if normalized_brand in product.brand.lower()
        ]
    if color.strip():
        normalized_color = color.strip().lower()
        products = [product for product in products if product.color.lower() == normalized_color]
    if memory_size.strip():
        normalized_size = memory_size.strip().lower()
        products = [
            product for product in products if product.memory_size.lower() == normalized_size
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
