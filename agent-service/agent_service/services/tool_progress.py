import json
from typing import Any

from pydantic import ValidationError

from agent_service.models.chat import OrderPreview, ToolStep

_ACTIONS = {
    "search_products": "筛选商品",
    "get_product_detail": "读取商品详情",
    "get_product_inventory": "核对库存",
    "prepare_order": "核对下单信息",
}


def _summary(tool: str, output: Any) -> str | None:
    # Only expose known fields from mock commerce responses, never raw tool errors.
    if isinstance(output, str):
        try:
            output = json.loads(output)
        except ValueError:
            return None
    if tool == "search_products" and isinstance(output, dict):
        output = output.get("result")
    if tool == "search_products" and isinstance(output, list):
        return f"找到 {len(output)} 款符合条件的商品" if output else "未找到符合条件的商品"
    if not isinstance(output, dict) or not isinstance(output.get("name"), str):
        return None
    name = output["name"][:64]
    if tool == "get_product_detail":
        return f"已读取 {name} 的商品详情"
    if tool == "get_product_inventory" and isinstance(output.get("stock"), int):
        return f"{name} · 库存 {output['stock']} 件"
    return None


class ToolProgress:
    """Match parallel calls using the same SDK item format in live and saved runs."""

    def __init__(self) -> None:
        self.calls: dict[str, ToolStep] = {}

    def update(self, item: dict[str, Any]) -> ToolStep | None:
        call_id = item.get("call_id")
        if not isinstance(call_id, str) or not call_id:
            return None
        previous = self.calls.get(call_id)
        if item.get("type") == "function_call":
            tool = item.get("name")
            if previous or tool not in _ACTIONS:
                return None
            step = ToolStep(
                id=len(self.calls) + 1, tool=tool, status="running", text=f"正在{_ACTIONS[tool]}"
            )
        elif item.get("type") == "function_call_output" and previous and previous.status == "running":
            output = item.get("output")
            preview = None
            if previous.tool == "prepare_order":
                try:
                    preview = OrderPreview.model_validate_json(output)
                except ValidationError:
                    pass
                summary = "已核对商品、数量和价格" if preview else None
            else:
                summary = _summary(previous.tool, output)
            step = ToolStep(
                id=previous.id,
                tool=previous.tool,
                status="completed" if summary else "failed",
                text=summary or f"{_ACTIONS[previous.tool]}失败",
                order_preview=preview,
            )
        else:
            return None
        self.calls[call_id] = step
        return step
