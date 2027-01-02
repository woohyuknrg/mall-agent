# SPEC 驱动商品推荐课堂演示与验收

本文档用于演示 SPEC 如何贯穿“Plan 准入 → 搜索参数生成 → 商品业务搜索 → 模型筛选排序 → 最终推荐与代码复核”的完整链路。所有商品、价格、库存和历史数据均为教学 Mock 数据。

## 1. 启动项目

在仓库根目录执行：

```bash
make install
make dev
```

打开：

- 导购页面：<http://127.0.0.1:3000/chat>
- 服务状态：<http://127.0.0.1:3000/status>
- Agent API 文档：<http://127.0.0.1:8001/docs>
- 商城 API 文档：<http://127.0.0.1:8002/docs>

默认使用 `agent-service/config.yaml` 中的 DeepSeek 配置，密钥从 `agent-service/.env` 的 `OPENAI_API_KEY` 读取。

课堂演示直接打开 `/chat`，依次输入第 4 节的六轮消息即可。右侧“采购计划”面板会同步展示：

1. 当前 SPEC 版本与已确认需求。
2. 模型通过 Tool Calling 生成的搜索参数 JSON。
3. 代码校验后的参数与实际调用 mall-service 的参数。
4. 业务接口返回的原始候选商品。
5. 模型筛选排序后的最终推荐、理由和主要取舍。

## 2. Mock 笔记本数据

商品数据位于 `mall-service/mall_service/repositories/product_repository.py`。

| SKU | 商品 | 价格 | 内存 | 重量 | 显卡 | 主要特点 |
| --- | --- | ---: | ---: | ---: | --- | --- |
| NB-XP14 | 星河 Pro 14 | 8299 | 32GB | 1.38kg | 集成显卡 Intel Arc | 轻便、长续航、适合开发 |
| NB-B26 | 极光 Studio 16 | 9199 | 32GB | 1.95kg | RTX 5070 | 开发与游戏比较均衡 |
| NB-FG15 | 峰岚 Gaming 15 | 9699 | 32GB | 2.35kg | RTX 5070 Ti | 游戏性能较强 |
| NB-AIR14 | 云翼 Air 14 | 8699 | 16GB | 1.20kg | 集成显卡 Intel Arc | 极致轻便、长续航 |
| NB-RK16 | 磐石 Developer 16 | 9499 | 64GB | 2.10kg | 集成显卡 Intel Arc | 大内存、适合多容器开发 |
| NB-TQ16 | 天启 Pro 16 | 11999 | 64GB | 1.85kg | RTX 5070 | 高配置全能本、超出初始预算 |

商城搜索接口为普通业务接口，不理解 SPEC、不调用大模型：

```text
GET /api/v1/products
  ?category=laptop
  &max_price=10000
  &min_memory_gb=16
  &max_weight_kg=1.5
  &keyword=开发
  &tags=轻薄本&tags=开发
```

商品结果包含 SKU、名称、品牌、价格、库存、CPU、GPU、内存、硬盘、重量、屏幕、续航、特点、适用场景和标签，足够支撑模型后续筛选与解释。

## 3. 每轮推荐执行与持久化

每一轮信息收集 Checkpoint 通过后：

1. 搜索参数生成 Agent 同时接收完整 SPEC 和 `search_products` Tool 定义，通过 Tool Calling 输出 JSON 参数。
2. 代码校验器强制执行硬约束映射：
   - 已确认预算上限 → `max_price`。
   - 已确认最低内存硬约束 → `min_memory_gb`。
   - 已确认最大重量硬约束 → `max_weight_kg`。
   - 软偏好、用途、痛点不得升级为硬过滤条件。
3. Runtime 使用校验后的参数调用 mall-service，并保存原始候选。
4. 原始候选经过可程序化硬约束检查后交给主推荐 Agent；主 Agent 再结合完整 SPEC、软偏好、用途和真实商品属性筛选排序并生成推荐。
5. 最终回复完成后，代码解析推荐 SKU/商品名，剔除不在合格候选中的商品，并保存最终推荐、理由与取舍。

每轮记录写入 `spec_recommendation_runs` 表，可通过以下接口回查：

```text
GET /api/v1/conversations/{conversation_id}/recommendation-runs
```

记录包含：`spec_version`、模型生成的 Tool Arguments、校验后参数、实际业务参数、校验说明、原始候选、合格候选、最终推荐和执行状态。

## 4. 六轮连续对话演示

建议在一个新会话中按顺序输入以下消息。

### 第一轮：基础商品推荐

用户输入：

> 帮我推荐一台一万元以内的笔记本，主要写代码，偶尔玩游戏，至少要 16GB 内存。

预期 SPEC 变化：

- 类目：`laptop`。
- 预算上限：10000 元，硬约束。
- 主要用途：编程开发为主、游戏为辅。
- 最低内存：16GB，硬约束。

预期搜索参数：

```json
{"max_price": 10000, "min_memory_gb": 16}
```

预期原始候选：`NB-XP14`、`NB-B26`、`NB-FG15`、`NB-AIR14`、`NB-RK16`，共 5 款；`NB-TQ16` 因 11999 元超预算被业务接口过滤。

预期推荐效果：结合开发和偶尔游戏，在性价比、独显性能与便携间排序，并说明游戏性能与重量取舍。

实际测试结果：

- 模型 Tool Arguments 包含 `max_price: 10000`、`min_memory_gb: 16`，其余可选参数为空。
- 校验后及实际业务参数均为 `max_price=10000&min_memory_gb=16`。
- 原始候选按接口顺序返回：`NB-XP14`、`NB-B26`、`NB-FG15`、`NB-AIR14`、`NB-RK16`。
- 模型最终排序：1. `NB-B26` 极光 Studio 16；2. `NB-RK16` 磐石 Developer 16；3. `NB-XP14` 星河 Pro 14。
- 推荐理由引用了 32GB 内存、RTX 5070、i9 级 CPU、重量和续航等真实商品字段。

### 第二轮：增加轻便偏好

用户输入：

> 我经常出差，还是轻便优先，其他要求不变。

预期 SPEC 变化：

- 增加便携/轻便优先的软偏好。
- 预算上限、最低内存 16GB、用途保持不变。

预期搜索参数：与第一轮相同，不能出现 `max_weight_kg`。

预期候选：与第一轮相同 5 款。

预期推荐效果：轻便机型优先级明显提升，星河 Pro 14、云翼 Air 14 排名靠前，同时说明轻薄与游戏性能的取舍。

实际测试结果：

- SPEC 记录 `portability=daily_commute`，并记录 `weight_kg <= 1.5` 为 **软偏好**。
- 模型生成的 `max_weight_kg` 为 `null`；校验后和实际业务参数仍为 `max_price=10000, min_memory_gb=16`。
- 原始候选仍为第一轮 5 款。
- 模型最终排序：1. `NB-XP14` 星河 Pro 14；2. `NB-AIR14` 云翼 Air 14；3. `NB-B26` 极光 Studio 16。
- 推荐理由明确说明星河 1.38kg、云翼 1.20kg，并指出游戏性能弱于独显机型。

### 第三轮：修改为大内存优先

用户输入：

> 不用考虑轻便了，我现在经常同时运行很多容器，大内存优先。

预期 SPEC 变化：

- 移除轻便优先。
- 增加大内存优先的软偏好。
- 最低内存硬约束仍是 16GB。

预期搜索参数：与前两轮相同，不能擅自增加最低内存过滤。

预期候选：仍为 5 款。

预期推荐效果：64GB 的磐石 Developer 16 成为首选，并说明其对多容器开发的价值及集成显卡取舍。

实际测试结果：

- SPEC 软偏好被清空，新增 `memory_priority=high`，记录多容器内存痛点；`portability=not_needed`。
- 最低内存硬约束仍为 16GB。
- 搜索参数、实际业务参数和 5 款原始候选均保持不变。
- 模型最终排序：1. `NB-RK16` 磐石 Developer 16；2. `NB-B26` 极光 Studio 16；3. `NB-XP14` 星河 Pro 14。
- 推荐理由明确引用 64GB 内存、2TB SSD 与多容器场景，并指出集成显卡的游戏取舍。

### 第四轮：软偏好升级为硬约束

用户输入：

> 那就必须至少 32GB 内存，其他要求不变。

预期 SPEC 变化：

- 最低内存硬约束由 16GB 修改为 32GB。
- 保留大内存优先软偏好、用途和预算。

预期搜索参数：

```json
{"max_price": 10000, "min_memory_gb": 32}
```

预期候选：`NB-XP14`、`NB-B26`、`NB-FG15`、`NB-RK16`，共 4 款；16GB 的 `NB-AIR14` 被业务接口直接过滤。

预期推荐效果：保留大内存优先，磐石 Developer 16 继续优先；说明剩余候选均在预算内且满足 32GB 硬约束。

实际测试结果：

- 模型生成的 Tool Arguments 为 `max_price: 10000, min_memory_gb: 32`，代码校验一致。
- 实际业务参数 `category=laptop, max_price=10000, min_memory_gb=32`。
- 原始候选仅 4 款，`NB-AIR14` 已被过滤。
- 模型最终排序：1. `NB-RK16`；2. `NB-B26`；3. `NB-XP14`。
- 回复明确说明原 16GB 候选已排除。

### 第五轮：修改预算

用户输入：

> 预算降到 9000 元以内，其他要求不变。

预期 SPEC 变化：

- 预算上限更新为 9000 元。
- 最低内存 32GB 保持不变。

预期搜索参数：

```json
{"max_price": 9000, "min_memory_gb": 32}
```

预期候选：只剩 `NB-XP14` 星河 Pro 14。

预期推荐效果：推荐星河 Pro 14，并如实说明 32GB 内存和集成显卡的性能取舍。

实际测试结果：

- 生成的参数、校验后参数、实际业务参数均与预期一致。
- 原始候选和合格候选均只有 `NB-XP14`。
- 最终推荐为 `NB-XP14`；理由引用 8299 元、32GB、1TB SSD、Core Ultra 7 和集成显卡取舍。

### 第六轮：没有符合要求的商品

用户输入：

> 内存必须至少 64GB，预算还是 9000 元。

预期 SPEC 变化：

- 最低内存硬约束更新为 64GB。
- 预算上限保持 9000 元。

预期搜索参数：

```json
{"max_price": 9000, "min_memory_gb": 64}
```

预期候选：空列表。

预期效果：明确告知没有符合全部硬约束的商品，不擅自提高预算或降低内存要求，并询问是否愿意调整条件。

实际测试结果：

- 模型生成、校验后及实际业务参数均为 `max_price=9000, min_memory_gb=64`。
- 原始候选为空，Plan 状态为 `waiting_user`，未调用最终推荐模型。
- Agent 回复：“按预算不超过 9000 元、内存至少 64GB 筛选后，模拟商城暂时没有完全匹配的商品。可以适当提高预算、降低最低内存，或放宽重量和品牌限制。你愿意调整哪一项？”
- 没有产生任何违反硬约束的推荐商品。

## 5. 自动化测试

执行：

```bash
make test
```

重点确定性测试：

- `test_spec_recommendation.py`：硬约束映射、软偏好不升级、六轮参数变化、Agents SDK Tool Calling 捕获原始参数、实际业务参数、原始候选与最终推荐分开持久化、违规 SKU 剔除。
- `test_plan_engine.py`：Checkpoint 未通过不搜索、信息齐全才推荐、上下文跨轮复用、软偏好变化保持参数与候选集合、失败与无候选纠偏。
- `mall-service/tests/test_api.py`：`max_price`、`min_memory_gb`、`max_weight_kg`、`keyword`、`tags` 搜索及六款教学数据。

## 6. 真实模型端到端验收记录

验收环境：

- DeepSeek 配置：`deepseek-flash`，`wire_api=responses`。
- 通过隔离端口真实启动 web、agent-service、mall-service、mcp-server。
- 通过 `/api/agent/chat` SSE 接口使用用户 `demo-shopper-0001` 连续完成六轮对话。

验收结论：

| 轮次 | 模型生成参数 | 校验/业务参数 | 原始候选数量 | 最终结果 |
| --- | --- | --- | ---: | --- |
| 1 | max_price=10000, min_memory_gb=16 | 相同 | 5 | 完成推荐，首选极光 Studio 16 |
| 2 | max_price=10000, min_memory_gb=16, max_weight_kg=null | 相同 | 5 | 重新排序，首选星河 Pro 14、云翼 Air 14 排第二 |
| 3 | 参数同上 | 相同 | 5 | 重新排序，磐石 Developer 16 成为首选 |
| 4 | max_price=10000, min_memory_gb=32 | 相同 | 4 | 云翼 Air 14 被过滤，磐石 Developer 16 首选 |
| 5 | max_price=9000, min_memory_gb=32 | 相同 | 1 | 推荐星河 Pro 14 |
| 6 | max_price=9000, min_memory_gb=64 | 相同 | 0 | 明确无匹配，询问是否放宽条件，不推荐 |

持久化检查：`spec_recommendation_runs` 共保存 6 条本轮执行记录；会话详情保留最新 Plan、SPEC 和推荐 trace。真实测试结束后临时启动的四个服务已停止。
