from mall_service.models.product import Product

_PRODUCTS = [
    Product(
        sku="NB-B26",
        name="极光 Studio 16",
        category="laptop",
        price=9199,
        stock=12,
        summary="16 英寸全能本，独显与大内存兼顾，适合开发、剪辑和大型游戏。",
        highlights=["32GB 内存", "RTX 5070 独显", "16 英寸 2.5K 屏"],
        use_cases=["开发", "视频剪辑", "游戏"],
        weight_kg=1.95,
    ),
    Product(
        sku="NB-XP14",
        name="星河 Pro 14",
        category="laptop",
        price=8699,
        stock=28,
        summary="14 英寸轻薄本，续航和便携性优先，适合日常开发、办公与通勤。",
        highlights=["32GB 内存", "1.38kg 轻薄机身", "长续航"],
        use_cases=["开发", "办公", "通勤"],
        weight_kg=1.38,
    ),
    Product(
        sku="NB-FG15",
        name="峰岚 Gaming 15",
        category="laptop",
        price=9999,
        stock=8,
        summary="性能释放更激进，适合大型游戏和高负载渲染，便携性一般。",
        highlights=["32GB 内存", "RTX 5070 Ti 独显", "高刷屏"],
        use_cases=["游戏", "视频剪辑", "渲染"],
        weight_kg=2.35,
    ),
    Product(
        sku="NB-AIR13",
        name="云帆 Air 13",
        category="laptop",
        price=6299,
        stock=19,
        summary="轻巧安静的学生与办公本，满足文档、网课和轻量编程。",
        highlights=["16GB 内存", "1.16kg 轻量机身", "长续航"],
        use_cases=["办公", "学习", "通勤"],
        weight_kg=1.16,
    ),
]


def list_all() -> list[Product]:
    return list(_PRODUCTS)


def get(sku: str) -> Product | None:
    return next((product for product in _PRODUCTS if product.sku == sku), None)
