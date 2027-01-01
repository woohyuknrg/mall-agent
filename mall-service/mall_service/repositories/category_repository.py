from mall_service.models.category import (
    CategoryAttributeDefinition,
    CategoryAttributesResponse,
    CategorySummary,
)

_CATEGORIES = [
    CategorySummary(
        id="phone",
        name="手机",
        aliases=["手机", "智能手机", "phone", "smartphone"],
    ),
    CategorySummary(
        id="laptop",
        name="电脑",
        aliases=["电脑", "笔记本", "笔记本电脑", "laptop", "notebook"],
    ),
]

_ATTRIBUTES: dict[str, list[CategoryAttributeDefinition]] = {
    "phone": [
        CategoryAttributeDefinition(
            key="color",
            label="颜色",
            value_type="enum",
            options=["土豪金", "银色", "黑色", "蓝色", "白色"],
        ),
        CategoryAttributeDefinition(
            key="memory_size",
            label="存储容量",
            value_type="enum",
            options=["128GB", "256GB", "512GB", "1TB"],
            required=True,
        ),
        CategoryAttributeDefinition(
            key="network",
            label="网络制式",
            value_type="enum",
            options=["5G", "4G"],
        ),
    ],
    "laptop": [
        CategoryAttributeDefinition(
            key="color",
            label="颜色",
            value_type="enum",
            options=["深空灰", "银色", "黑色", "白色"],
        ),
        CategoryAttributeDefinition(
            key="memory_size",
            label="内存容量",
            value_type="enum",
            options=["16GB", "32GB", "64GB"],
        ),
        CategoryAttributeDefinition(
            key="screen_size",
            label="屏幕尺寸",
            value_type="enum",
            options=["13.3英寸", "14英寸", "15.6英寸", "16英寸"],
        ),
    ],
}


def list_categories() -> list[CategorySummary]:
    return list(_CATEGORIES)


def resolve_category(category: str) -> CategorySummary | None:
    needle = category.strip().lower()
    for item in _CATEGORIES:
        if item.id.lower() == needle or needle in {alias.lower() for alias in item.aliases}:
            return item
    return None


def get_attributes(category: str) -> CategoryAttributesResponse | None:
    resolved = resolve_category(category)
    if resolved is None:
        return None
    definitions = _ATTRIBUTES[resolved.id]
    return CategoryAttributesResponse(
        category=resolved.id,
        attributes=[item.key for item in definitions],
        definitions=definitions,
    )
