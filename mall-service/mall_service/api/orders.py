import sqlite3
import time
import uuid
from contextlib import closing
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from mall_service.core.config import get_settings
from mall_service.repositories import product_repository

router = APIRouter(tags=["mock orders"])
UserId = Annotated[str, Header(alias="X-User-Id", pattern=r"^[A-Za-z0-9_-]{8,64}$")]
ConversationId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
OrderId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: ConversationId
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(strict=True, ge=1)
    ttl_seconds: int = Field(ge=1, le=86400)


class Draft(BaseModel):
    draft_id: OrderId
    sku: str
    name: str
    quantity: int
    price: int
    expires_at: int


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: ConversationId
    draft_id: OrderId
    confirmed: StrictBool


class Order(BaseModel):
    order_id: OrderId
    draft_id: OrderId | None = None
    sku: str
    name: str
    quantity: int
    price: int
    total: int
    status: Literal["pending", "paid"]


def _connect() -> sqlite3.Connection:
    path = get_settings().order_db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS mock_orders (
            user_id TEXT NOT NULL, order_id TEXT NOT NULL, sku TEXT NOT NULL,
            name TEXT NOT NULL, quantity INTEGER NOT NULL, price INTEGER NOT NULL,
            total INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            PRIMARY KEY(user_id, order_id)
        );
        CREATE TABLE IF NOT EXISTS order_drafts (
            draft_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
            sku TEXT NOT NULL, name TEXT NOT NULL, quantity INTEGER NOT NULL,
            price INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            state TEXT NOT NULL DEFAULT 'ready', order_id TEXT UNIQUE
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_ready_draft
            ON order_drafts(user_id, conversation_id) WHERE state='ready';
    """)
    return db


_ORDER_QUERY = """
    SELECT o.*, d.draft_id FROM mock_orders o LEFT JOIN order_drafts d
        ON d.order_id=o.order_id AND d.user_id=o.user_id WHERE o.user_id=?
"""


def _find(db: sqlite3.Connection, user_id: str, order_id: str) -> Order:
    row = db.execute(_ORDER_QUERY + " AND o.order_id=?", (user_id, order_id)).fetchone()
    if not row:
        raise HTTPException(404, "订单不存在")
    return Order(**row)


@router.get("/orders")
def list_orders(user_id: UserId) -> list[Order]:
    with closing(_connect()) as db:
        rows = db.execute(_ORDER_QUERY + " ORDER BY o.rowid DESC", (user_id,))
        return [Order(**row) for row in rows]


@router.get("/orders/{order_id}")
def get_order(order_id: OrderId, user_id: UserId) -> Order:
    with closing(_connect()) as db:
        return _find(db, user_id, order_id)


@router.post("/order-drafts")
def prepare(request: Prepare, user_id: UserId) -> Draft:
    product = product_repository.get(request.sku)
    if not product:
        raise HTTPException(404, "商品不存在")
    if product.stock < request.quantity:
        raise HTTPException(409, "库存不足，请调整数量")
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        draft = Draft(
            draft_id=uuid.uuid4().hex,
            sku=product.sku,
            name=product.name,
            price=product.price,
            quantity=request.quantity,
            expires_at=int(time.time()) + request.ttl_seconds,
        )
        db.execute(
            """UPDATE order_drafts SET state='superseded'
               WHERE user_id=? AND conversation_id=? AND state='ready'""",
            (user_id, request.conversation_id),
        )
        db.execute(
            """INSERT INTO order_drafts
               (draft_id,user_id,conversation_id,sku,name,quantity,price,expires_at)
               VALUES (:draft_id,:user_id,:conversation_id,:sku,:name,:quantity,:price,:expires_at)""",
            {**draft.model_dump(), "user_id": user_id, "conversation_id": request.conversation_id},
        )
        return draft


@router.post("/orders")
def create_order(
    request: Confirmation,
    user_id: UserId,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> dict[str, str]:
    if not request.confirmed:
        raise HTTPException(400, "请先确认订单")
    if idempotency_key != request.draft_id:
        raise HTTPException(409, "幂等键与草稿不匹配")
    # The draft primary key serializes retries and maps to a single committed order.
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        draft = db.execute(
            "SELECT * FROM order_drafts WHERE draft_id=? AND user_id=? AND conversation_id=?",
            (idempotency_key, user_id, request.conversation_id),
        ).fetchone()
        if not draft:
            raise HTTPException(404, "订单草稿不存在")
        if draft["state"] == "confirmed":
            return {"order_id": draft["order_id"]}
        if draft["state"] != "ready":
            raise HTTPException(409, "确认卡已失效，请使用最新的确认卡")
        if draft["expires_at"] <= time.time():
            raise HTTPException(410, "确认卡已过期，请重新准备订单")
        product = product_repository.get(draft["sku"])
        if not product or product.price != draft["price"] or product.name != draft["name"]:
            raise HTTPException(409, "商品信息有变，请重新准备订单")
        if product.stock < draft["quantity"]:
            raise HTTPException(409, "库存不足，未创建订单，请调整数量")
        order_id = uuid.uuid4().hex
        db.execute(
            """INSERT INTO mock_orders(user_id, order_id, sku, name, quantity, price, total)
               VALUES (:user_id,:order_id,:sku,:name,:quantity,:price,:price * :quantity)""",
            {**draft, "order_id": order_id},
        )
        db.execute(
            "UPDATE order_drafts SET state='confirmed', order_id=? WHERE draft_id=?",
            (order_id, idempotency_key),
        )
        return {"order_id": order_id}


@router.post("/orders/{order_id}/pay")
def pay_order(order_id: OrderId, user_id: UserId) -> Order:
    with closing(_connect()) as db, db:
        db.execute(
            """UPDATE mock_orders SET status='paid'
               WHERE user_id=? AND order_id=? AND status='pending'""",
            (user_id, order_id),
        )
        return _find(db, user_id, order_id)
