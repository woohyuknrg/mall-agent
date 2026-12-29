from fastapi.testclient import TestClient

from mall_service.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "mall-service"
    assert payload["product_count"] == 4


def test_list_products() -> None:
    response = client.get("/api/v1/products")

    assert response.status_code == 200
    first = response.json()[0]
    assert first["sku"] == "NB-B26"
    assert first["name"] == "极光 Studio 16"
    assert first["price"] == 9199
    assert first["stock"] == 12
    assert first["category"] == "laptop"
    assert "RTX 5070 独显" in first["highlights"]
    assert "开发" in first["use_cases"]


def test_filter_products() -> None:
    response = client.get("/api/v1/products", params={"max_price": 9000})

    assert response.status_code == 200
    assert [product["sku"] for product in response.json()] == ["NB-XP14", "NB-AIR13"]


def test_filter_products_by_range_keyword_and_use_case() -> None:
    price_response = client.get(
        "/api/v1/products",
        params={"min_price": 9000, "max_price": 9500},
    )
    keyword_response = client.get("/api/v1/products", params={"keyword": "Studio"})
    use_case_response = client.get("/api/v1/products", params={"use_case": "游戏"})

    assert [product["sku"] for product in price_response.json()] == ["NB-B26"]
    assert [product["sku"] for product in keyword_response.json()] == ["NB-B26"]
    assert [product["sku"] for product in use_case_response.json()] == [
        "NB-B26",
        "NB-FG15",
    ]


def test_get_product_not_found() -> None:
    response = client.get("/api/v1/products/UNKNOWN")

    assert response.status_code == 404
