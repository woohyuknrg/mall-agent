from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from mall_service.core.config import get_settings
from mall_service.main import app
from mall_service.repositories import product_repository

client = TestClient(app)
owner = {"X-User-Id": "order-user-a"}
other = {"X-User-Id": "order-user-b"}
url = "/api/v1/orders"
draft_url = "/api/v1/order-drafts"
preview = {"conversation_id": "conversation-a", "sku": "NB-B26", "quantity": 2, "ttl_seconds": 900}


@pytest.fixture(autouse=True)
def isolated_orders(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "order_db_path", tmp_path / "orders.sqlite3")


def prepare():
    response = client.post(draft_url, headers=owner, json=preview)
    assert response.status_code == 200
    draft = response.json()
    assert "order_id" not in draft and draft["price"] == 9199
    return {
        "draft_id": draft["draft_id"],
        "conversation_id": preview["conversation_id"],
        "confirmed": True,
    }


def confirm(body, user=owner):
    return client.post(url, headers={**user, "Idempotency-Key": body["draft_id"]}, json=body)


def test_unconfirmed_tampered_or_foreign_drafts_never_create_orders():
    body = prepare()
    assert client.get(url, headers=owner).json() == []
    assert confirm({**body, "confirmed": False}).status_code == 400
    assert confirm({**body, "price": 1}).status_code == 422
    assert confirm({**body, "conversation_id": "conversation-b"}).status_code == 404
    assert confirm(body, other).status_code == 404
    assert client.post(url, headers=owner, json=body).status_code == 422
    invalid = {**owner, "Idempotency-Key": "wrong"}
    assert client.post(url, headers=invalid, json=body).status_code == 409
    prepare()
    assert confirm(body).status_code == 409
    assert client.get(url, headers=owner).json() == []
    assert client.get(url, headers=other).json() == []


def test_expired_draft(monkeypatch):
    body = prepare()
    monkeypatch.setattr("mall_service.api.orders.time", type("Clock", (), {"time": lambda: 10**12}))
    assert confirm(body).status_code == 410
    assert client.get(url, headers=owner).json() == []


def test_create_and_pay_are_idempotent_and_scoped():
    body = prepare()
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(confirm, [body] * 4))
    ids = {result.json()["order_id"] for result in responses}
    assert len(ids) == 1
    order_id = ids.pop()
    assert order_id != body["draft_id"]
    detail = f"{url}/{order_id}"
    first = client.get(detail, headers=owner).json()
    assert first["total"] == 18398 and first["status"] == "pending"
    assert first["draft_id"] == body["draft_id"]
    assert client.get(url, headers=owner).json() == [first]
    assert client.get(detail, headers=other).status_code == 404
    assert client.get(url, headers=other).json() == []
    pay = f"{detail}/pay"
    assert client.post(pay, headers=other).status_code == 404
    assert client.get(url, headers=owner).json() == [first]
    paid = {**first, "status": "paid"}
    for _ in range(2):
        assert client.post(pay, headers=owner).json() == paid
    assert confirm(body).json()["order_id"] == order_id
    assert client.get(url, headers=owner).json() == [paid]


@pytest.mark.parametrize("change", [{"stock": 1}, {"price": 1}])
def test_stock_or_price_changed_after_prepare(monkeypatch, change):
    body = prepare()
    product = product_repository.get(preview["sku"]).model_copy(update=change)
    monkeypatch.setattr(product_repository, "get", lambda sku: product)
    response = confirm(body)
    assert response.status_code == 409
    if "stock" in change:
        assert "库存不足" in response.json()["detail"]
    assert client.get(url, headers=owner).json() == []


@pytest.mark.parametrize(
    "change, code",
    [
        ({"sku": "MISSING"}, 404),
        ({"quantity": 0}, 422),
        ({"price": 1}, 422),
        ({"quantity": 13}, 409),
    ],
)
def test_invalid_prepare_does_not_create_record(change, code):
    assert client.post(draft_url, headers=owner, json={**preview, **change}).status_code == code
    assert client.get(url, headers=owner).json() == []
