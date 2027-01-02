import uuid

from fastapi.testclient import TestClient

from mall_service.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "mall-service"
    assert payload["product_count"] == 11


def test_list_products() -> None:
    response = client.get("/api/v1/products")

    assert response.status_code == 200
    first = response.json()[0]
    assert first["sku"] == "NB-XP14"
    assert first["name"] == "星河 Pro 14"
    assert first["brand"] == "华为"
    assert first["price"] == 8299
    assert first["stock"] == 28
    assert first["category"] == "laptop"
    assert "开发" in first["use_cases"]
    assert first["memory_gb"] == 32
    assert "Intel Arc" in first["gpu"]
    assert first["cpu"] == "Intel Core Ultra 7 155H"
    assert first["storage"] == "1TB SSD"
    assert first["screen_inches"] == 14.0
    assert first["battery_hours"] == 12.0
    assert first["color"] == "银色"
    assert first["memory_size"] == "32GB"
    assert first["screen_size"] == "14英寸"
    assert "轻薄本" in first["tags"]


def test_filter_products() -> None:
    response = client.get(
        "/api/v1/products", params={"max_price": 9000, "category": "laptop"}
    )

    assert response.status_code == 200
    assert [product["sku"] for product in response.json()] == ["NB-XP14", "NB-AIR14"]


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

    assert [product["sku"] for product in price_response.json()] == ["NB-B26", "NB-RK16"]
    assert [product["sku"] for product in keyword_response.json()] == ["NB-B26"]
    assert [product["sku"] for product in use_case_response.json()] == [
        "NB-B26",
        "NB-FG15",
        "NB-TQ16",
    ]
    assert [product["sku"] for product in brand_response.json()] == ["NB-B26", "NB-RK16"]


def test_search_by_new_spec_filters_and_tags() -> None:
    response = client.get(
        "/api/v1/products",
        params={
            "category": "laptop",
            "max_price": 10000,
            "min_memory_gb": 16,
        },
    )
    assert [item["sku"] for item in response.json()] == [
        "NB-XP14",
        "NB-B26",
        "NB-FG15",
        "NB-AIR14",
        "NB-RK16",
    ]

    light = client.get(
        "/api/v1/products",
        params={"category": "laptop", "min_memory_gb": 32, "max_weight_kg": 1.5},
    )
    assert [item["sku"] for item in light.json()] == ["NB-XP14"]

    tagged = client.get(
        "/api/v1/products",
        params=[("category", "laptop"), ("tags", "轻薄本"), ("tags", "开发")],
    )
    assert [item["sku"] for item in tagged.json()] == ["NB-XP14"]

    none = client.get(
        "/api/v1/products",
        params={"category": "laptop", "max_price": 9000, "min_memory_gb": 64},
    )
    assert none.json() == []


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


def test_mock_order_history_browsing_and_cart_are_seeded_for_demo_user() -> None:
    headers = {"X-User-Id": "demo-shopper-0001"}
    orders = client.get("/api/v1/order-history", headers=headers, params={"category": "laptop"})
    assert orders.status_code == 200
    assert orders.json()[0]["history_id"] == "HIST-DEMO-0001"
    assert orders.json()[0]["memory_size"] == "16GB"

    browsing = client.get("/api/v1/browsing-history", headers=headers, params={"category": "laptop"})
    assert browsing.status_code == 200
    assert [item["sku"] for item in browsing.json()] == ["NB-XP14", "NB-B26"]

    cart = client.get("/api/v1/cart", headers=headers, params={"category": "laptop"})
    assert cart.status_code == 200
    assert [(item["sku"], item["quantity"]) for item in cart.json()] == [("NB-XP14", 1)]


def test_empty_user_can_add_cart_item_and_query_context() -> None:
    headers = {"X-User-Id": f"empty-user-{uuid.uuid4().hex[:8]}"}
    assert client.get("/api/v1/order-history", headers=headers).json() == []
    assert client.get("/api/v1/browsing-history", headers=headers).json() == []
    assert client.get("/api/v1/cart", headers=headers).json() == []

    added = client.post("/api/v1/cart/items", headers=headers, json={"sku": "NB-B26", "quantity": 2})
    assert added.status_code == 200
    assert added.json()["sku"] == "NB-B26"
    assert added.json()["quantity"] == 2
    cart = client.get("/api/v1/cart", headers=headers, params={"category": "电脑"}).json()
    assert len(cart) == 1 and cart[0]["memory_gb"] == 32
