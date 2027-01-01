from fastapi.testclient import TestClient

from mall_service.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "mall-service"
    assert payload["product_count"] == 9


def test_list_products() -> None:
    response = client.get("/api/v1/products")

    assert response.status_code == 200
    first = response.json()[0]
    assert first["sku"] == "NB-B26"
    assert first["name"] == "极光 Studio 16"
    assert first["brand"] == "联想"
    assert first["price"] == 9199
    assert first["stock"] == 12
    assert first["category"] == "laptop"
    assert "RTX 5070 独显" in first["highlights"]
    assert "开发" in first["use_cases"]
    assert first["memory_gb"] == 32
    assert "RTX 5070" in first["gpu"]
    assert first["screen_inches"] == 16.0
    assert first["battery_hours"] == 7.5
    assert first["color"] == "深空灰"
    assert first["memory_size"] == "32GB"
    assert first["screen_size"] == "16英寸"


def test_filter_products() -> None:
    response = client.get(
        "/api/v1/products", params={"max_price": 9000, "category": "laptop"}
    )

    assert response.status_code == 200
    assert [product["sku"] for product in response.json()] == ["NB-XP14", "NB-AIR13"]


def test_filter_products_by_range_keyword_and_use_case() -> None:
    price_response = client.get(
        "/api/v1/products",
        params={"min_price": 9000, "max_price": 9500, "category": "laptop"},
    )
    keyword_response = client.get("/api/v1/products", params={"keyword": "Studio"})
    use_case_response = client.get(
        "/api/v1/products", params={"use_case": "游戏", "category": "laptop"}
    )
    brand_response = client.get(
        "/api/v1/products", params={"brand": "联想", "category": "laptop"}
    )

    assert [product["sku"] for product in price_response.json()] == ["NB-B26"]
    assert [product["sku"] for product in keyword_response.json()] == ["NB-B26"]
    assert [product["sku"] for product in use_case_response.json()] == [
        "NB-B26",
        "NB-FG15",
    ]
    assert [product["sku"] for product in brand_response.json()] == ["NB-B26"]


def test_categories_and_attributes_are_discoverable() -> None:
    categories = client.get("/api/v1/categories")
    assert categories.status_code == 200
    assert [item["id"] for item in categories.json()] == ["phone", "laptop"]
    assert "手机" in categories.json()[0]["aliases"]

    phone = client.get("/api/v1/categories/phone/attributes")
    assert phone.status_code == 200
    payload = phone.json()
    assert payload["category"] == "phone"
    assert payload["attributes"] == ["color", "memory_size", "network"]
    color = next(item for item in payload["definitions"] if item["key"] == "color")
    memory = next(item for item in payload["definitions"] if item["key"] == "memory_size")
    assert "土豪金" in color["options"]
    assert memory["label"] == "存储容量"
    assert memory["options"] == ["128GB", "256GB", "512GB", "1TB"]

    laptop = client.get("/api/v1/categories/电脑/attributes")
    assert laptop.status_code == 200
    assert laptop.json()["category"] == "laptop"
    assert laptop.json()["attributes"] == ["color", "memory_size", "screen_size"]
    assert client.get("/api/v1/categories/air-conditioner/attributes").status_code == 404


def test_filter_phone_variants_by_category_brand_and_attributes() -> None:
    response = client.get(
        "/api/v1/products",
        params={
            "category": "phone",
            "brand": "苹果",
            "color": "土豪金",
            "memory_size": "256GB",
        },
    )

    assert response.status_code == 200
    assert [product["sku"] for product in response.json()] == ["PH-APL-GOLD-256"]


def test_get_product_not_found() -> None:
    response = client.get("/api/v1/products/UNKNOWN")

    assert response.status_code == 404
