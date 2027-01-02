import json
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Query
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


class OrderHistoryItem(BaseModel):
    history_id: str
    sku: str
    name: str
    brand: str
    category: str
    price: int
    purchased_at: str
    color: str = ""
    memory_size: str = ""
    memory_gb: int = 0
    gpu: str = ""
    weight_kg: float = 0
    use_cases: list[str] = Field(default_factory=list)


class BrowsingHistoryItem(BaseModel):
    sku: str
    name: str
    brand: str
    category: str
    price: int
    stock: int
    color: str = ""
    memory_size: str = ""
    memory_gb: int = 0
    gpu: str = ""
    screen_inches: float = 0
    weight_kg: float = 0
    battery_hours: float = 0
    use_cases: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    viewed_at: str
    view_count: int = 1


class CartItem(BaseModel):
    sku: str
    name: str
    brand: str
    category: str
    price: int
    stock: int
    quantity: int
    color: str = ""
    memory_size: str = ""
    memory_gb: int = 0
    gpu: str = ""
    screen_inches: float = 0
    weight_kg: float = 0
    battery_hours: float = 0
    use_cases: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    added_at: str


class CartItemRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(default=1, ge=1, le=20)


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
            created_at TEXT,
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
        CREATE TABLE IF NOT EXISTS mock_order_history (
            history_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            sku TEXT NOT NULL,
            name TEXT NOT NULL,
            price INTEGER NOT NULL,
            purchased_at TEXT NOT NULL,
            product_snapshot_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_order_history_user
            ON mock_order_history(user_id, purchased_at DESC);
        CREATE TABLE IF NOT EXISTS mock_browsing_history (
            user_id TEXT NOT NULL,
            sku TEXT NOT NULL,
            viewed_at TEXT NOT NULL,
            view_count INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(user_id, sku)
        );
        CREATE TABLE IF NOT EXISTS mock_cart_items (
            user_id TEXT NOT NULL,
            sku TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY(user_id, sku)
        );
    """)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(mock_orders)")}
    if "created_at" not in columns:
        db.execute("ALTER TABLE mock_orders ADD COLUMN created_at TEXT")
    _seed_demo_context(db)
    return db


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _seed_demo_context(db: sqlite3.Connection) -> None:
    demo_user = "demo-shopper-0001"
    old_product = product_repository.get("NB-AIR14")
    if old_product is not None:
        snapshot = old_product.model_dump(mode="json")
        snapshot.update({"price": 5499, "memory_size": "16GB", "memory_gb": 16})
        db.execute(
            """INSERT OR IGNORE INTO mock_order_history
               (history_id, user_id, sku, name, price, purchased_at, product_snapshot_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "HIST-DEMO-0001",
                demo_user,
                old_product.sku,
                old_product.name,
                5499,
                "2023-08-15T10:00:00Z",
                json.dumps(snapshot, ensure_ascii=False),
            ),
        )
    for sku, viewed_at, count in [
        ("NB-XP14", "2026-12-29T09:30:00Z", 3),
        ("NB-B26", "2026-12-28T15:10:00Z", 2),
    ]:
        if product_repository.get(sku):
            db.execute(
                """INSERT OR IGNORE INTO mock_browsing_history
                   (user_id, sku, viewed_at, view_count) VALUES (?, ?, ?, ?)""",
                (demo_user, sku, viewed_at, count),
            )
    if product_repository.get("NB-XP14"):
        db.execute(
            """INSERT OR IGNORE INTO mock_cart_items
               (user_id, sku, quantity, added_at) VALUES (?, ?, ?, ?)""",
            (demo_user, "NB-XP14", 1, "2026-12-29T10:00:00Z"),
        )
    db.commit()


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


def _matches_category(category: str, product_category: str) -> bool:
    normalized = category.strip().lower()
    if not normalized:
        return True
    aliases = {
        "laptop": {"laptop", "电脑", "笔记本", "笔记本电脑"},
        "phone": {"phone", "手机", "智能手机"},
    }
    return product_category in {normalized} or normalized in aliases.get(product_category, set())


def _order_history_item(
    history_id: str,
    product: dict,
    *,
    price: int,
    purchased_at: str,
) -> OrderHistoryItem:
    return OrderHistoryItem(
        history_id=history_id,
        sku=product["sku"],
        name=product["name"],
        brand=product.get("brand", ""),
        category=product.get("category", ""),
        price=price,
        purchased_at=purchased_at,
        color=product.get("color", ""),
        memory_size=product.get("memory_size", ""),
        memory_gb=int(product.get("memory_gb", 0)),
        gpu=product.get("gpu", ""),
        weight_kg=float(product.get("weight_kg", 0)),
        use_cases=list(product.get("use_cases", [])),
    )


@router.get("/order-history", response_model=list[OrderHistoryItem])
def get_order_history(
    user_id: UserId,
    category: str = "",
    limit: int = Query(default=5, ge=1, le=20),
) -> list[OrderHistoryItem]:
    items: list[OrderHistoryItem] = []
    with closing(_connect()) as db:
        rows = db.execute(
            """SELECT history_id, price, purchased_at, product_snapshot_json
               FROM mock_order_history WHERE user_id = ?
               ORDER BY purchased_at DESC""",
            (user_id,),
        ).fetchall()
        for row in rows:
            product = json.loads(row["product_snapshot_json"])
            if _matches_category(category, product.get("category", "")):
                items.append(
                    _order_history_item(
                        row["history_id"], product, price=row["price"], purchased_at=row["purchased_at"]
                    )
                )
        order_rows = db.execute(
            "SELECT order_id, sku, price, created_at FROM mock_orders WHERE user_id = ? ORDER BY rowid DESC",
            (user_id,),
        ).fetchall()
        for row in order_rows:
            product_model = product_repository.get(row["sku"])
            if product_model is None:
                continue
            product = product_model.model_dump(mode="json")
            if not _matches_category(category, product.get("category", "")):
                continue
            items.append(
                _order_history_item(
                    row["order_id"],
                    product,
                    price=row["price"],
                    purchased_at=row["created_at"] or "1970-01-01T00:00:00Z",
                )
            )
    items.sort(key=lambda item: item.purchased_at, reverse=True)
    return items[:limit]


@router.get("/browsing-history", response_model=list[BrowsingHistoryItem])
def get_browsing_history(
    user_id: UserId,
    category: str = "",
    limit: int = Query(default=10, ge=1, le=30),
) -> list[BrowsingHistoryItem]:
    items: list[BrowsingHistoryItem] = []
    with closing(_connect()) as db:
        rows = db.execute(
            """SELECT sku, viewed_at, view_count FROM mock_browsing_history
               WHERE user_id = ? ORDER BY viewed_at DESC""",
            (user_id,),
        ).fetchall()
    for row in rows:
        product = product_repository.get(row["sku"])
        if product is None or not _matches_category(category, product.category):
            continue
        items.append(
            BrowsingHistoryItem(
                **product.model_dump(),
                viewed_at=row["viewed_at"],
                view_count=row["view_count"],
            )
        )
    return items[:limit]


def _cart_items(db: sqlite3.Connection, user_id: str, category: str = "") -> list[CartItem]:
    rows = db.execute(
        "SELECT sku, quantity, added_at FROM mock_cart_items WHERE user_id = ? ORDER BY added_at DESC",
        (user_id,),
    ).fetchall()
    items: list[CartItem] = []
    for row in rows:
        product = product_repository.get(row["sku"])
        if product is None or not _matches_category(category, product.category):
            continue
        items.append(
            CartItem(
                **product.model_dump(),
                quantity=row["quantity"],
                added_at=row["added_at"],
            )
        )
    return items


@router.get("/cart", response_model=list[CartItem])
def get_cart(user_id: UserId, category: str = "") -> list[CartItem]:
    with closing(_connect()) as db:
        return _cart_items(db, user_id, category)


@router.post("/cart/items", response_model=CartItem)
def upsert_cart_item(request: CartItemRequest, user_id: UserId) -> CartItem:
    product = product_repository.get(request.sku)
    if product is None:
        raise HTTPException(404, "商品不存在")
    with closing(_connect()) as db, db:
        db.execute(
            """INSERT INTO mock_cart_items (user_id, sku, quantity, added_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(user_id, sku) DO UPDATE SET quantity=excluded.quantity""",
            (user_id, request.sku, request.quantity, _utc_now()),
        )
        item = next(
            (entry for entry in _cart_items(db, user_id, product.category) if entry.sku == request.sku),
            None,
        )
    if item is None:
        raise HTTPException(500, "购物车写入失败")
    return item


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
            """INSERT INTO mock_orders(user_id, order_id, sku, name, quantity, price, total, created_at)
               VALUES (:user_id,:order_id,:sku,:name,:quantity,:price,:price * :quantity,:created_at)""",
            {**draft, "order_id": order_id, "created_at": _utc_now()},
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
