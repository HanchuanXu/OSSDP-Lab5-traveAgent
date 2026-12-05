# 高德行程规划 Agent（LangGraph + 高德 MCP）

输入目的地城市、出行天数和出发日期，Agent 通过高德 MCP 查询城市坐标、逐日天气、景点/餐厅 POI 与路径，输出按天组织的 Markdown 行程表。

## 功能边界

- **事实数据**（坐标、POI、餐饮、距离、耗时、天气）全部来自高德 MCP；LLM 只负责从候选中挑选景点、分天与组织时间，不能编造地点。
- 天气来自高德 MCP 的逐日预报：按行程日期匹配，雨雪天（雨/雪/冰雹）会**优先选择室内景点**（博物馆、美术馆、商场等），并**禁用骑行**：1km 内路段步行，超过 1km 驾车；没有该日预报时不做天气调整。
- POI 搜索接口只返回摘要（无坐标），代码会用地点详情接口补全坐标、评分与人均消费。
- 输出表格列固定为：时间 / 地点·活动 / 类型 / 距离·耗时 / 备注。

## 快速开始

```bash
# 1. 创建虚拟环境（默认在当前目录生成 .venv）
uv venv --python 3.13.12

# 2. 按 pyproject.toml + uv.lock 同步依赖到该环境
uv sync

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入你自己的高德 Key 与 OpenAI 兼容模型配置

# 4. 启动 Web 界面
uv run streamlit run app/main.py
```

浏览器打开终端显示的地址（默认 http://localhost:8501），填写城市、天数、日期后点击「生成行程」，可直接复制或下载 Markdown。

### 虚拟环境命名与 `uv sync` 的作用

`uv venv` 默认创建 `.venv`，但**可以给隔离环境起名字**：

```bash
uv venv --python 3.13.12 travel-agent-env
```

这会在项目根目录生成 `travel-agent-env/`。注意：`uv sync` / `uv run` 默认只找项目根目录下的 `.venv`，所以自定义名字时必须设置 `UV_PROJECT_ENVIRONMENT`，否则 uv 会另建一个 `.venv`：

```bash
export UV_PROJECT_ENVIRONMENT=travel-agent-env   # 相对路径按项目根目录解析，也支持绝对路径
uv venv --python 3.13.12
uv sync
uv run streamlit run app/main.py
```

另一种做法是先激活自定义环境再用 `uv sync --active`，但上面的环境变量方式更不易出错。自定义环境目录 `travel-agent-env/` 已加入 `.gitignore`。

`uv sync` 的作用是**让环境精确等于项目声明**：

- 按 `pyproject.toml` 与 `uv.lock` 安装缺失依赖，并移除环境中未声明的多余包（精确同步）。
- 把当前项目以可编辑方式安装进环境；默认包含 `[dependency-groups] dev` 中的开发依赖（本项目为 pytest / pytest-asyncio）。
- 若环境不存在会自动创建；同步前默认会刷新 `uv.lock`。
- 常用参数：`--frozen` 不更新锁文件、`--locked` 要求锁文件已是最新（否则报错）、`--no-dev` 跳过开发依赖、`--inexact` 保留多余包、`--active` 同步到当前激活的虚拟环境。

因为 `uv run` 会自动找到项目下的环境并按需同步，本地开发通常不需要手动 `source .venv/bin/activate`。

## 环境变量

| 变量 | 说明 |
|---|---|
| `AMAP_API_KEY` | 在高德开放平台申请的 Web 服务 Key：<https://console.amap.com> |
| `AMAP_MCP_URL` | 可选，整串覆盖 MCP 地址，优先级高于 `AMAP_API_KEY` |
| `LLM_BASE_URL` | OpenAI 兼容接口地址，例如 `https://api.deepseek.com/v1` |
| `LLM_API_KEY` | 对应平台的 API Key |
| `LLM_MODEL` | 模型名，例如 `deepseek-chat` |
| `MCP_TIMEOUT` | 单次 MCP 调用超时秒数，默认 15 |
| `MCP_MIN_INTERVAL` | 两次 MCP 调用的最小间隔秒数，默认 0.35，用于避开高德 QPS 限流 |

**密钥安全**：不要把真实 Key 写进代码、README 或提交到版本控制。`.env` 已加入 `.gitignore`。如果此前在其他配置文件中暴露过 Key，建议到高德控制台轮换。

## 架构

```
app/main.py                 Streamlit 表单、进度、Markdown 渲染与下载
app/config.py               环境变量配置
app/state.py                LangGraph 状态
travel_agent/graph.py       状态图与条件边；graph_with_session 在单次运行内持有 MCP 会话
travel_agent/nodes.py       节点：定位 → 天气 → 检索+详情 → 剪枝 → LLM 编排 → 餐饮 → 路径 → 渲染 → 校验
travel_agent/mcp_client.py  高德 MCP 客户端：一次运行内复用同一会话（streamable_http，失败回退 sse）
travel_agent/tools.py       调用预算、超时与重试
travel_agent/normalize.py   高德返回结构防御式解析
travel_agent/markdown.py    确定性 Markdown 渲染（含逐日天气与调整说明）
travel_agent/prompts.py     提示词（含雨雪天室内优先规则）
travel_agent/weather_rules.py 雨雪判定、室内景点判定、按日期匹配天气
```

图的关键约束：LLM 结构化输出 `ItineraryDraft`，只含 `poi_id`、时间窗和备注；地点名称/地址由渲染阶段根据高德候选池回填。雨雪天的室内替换由确定性代码在 LLM 输出后执行，避免模型漏改；校验不通过时最多重试 2 次，仍失败则按距离规则生成降级行程并明确标注。

MCP 会话：Streamlit 每次提交都在同一个 `asyncio.run` 事件循环内建立会话、创建工具与图，运行结束后关闭；工具调用复用这条连接，不再为每次调用新建会话。调用之间按 `MCP_MIN_INTERVAL` 限速，避免高德 QPS 超限。

## 测试

```bash
uv run pytest -q
```

21 项离线测试覆盖返回结构归一化、天气规则、模型校验、Markdown 渲染、完整图流程、雨雪天室内/交通调整、降级分支、调用预算、会话复用与限流、密钥扫描，**不需要真实 Key**。

已用真实高德 MCP 验证：`maps_geo` 返回 `results`、`maps_weather` 返回 `forecasts`、POI 搜索只返回摘要需详情补全、`maps_distance` 返回 `results`；这些差异已在 `normalize.py` 中兼容。完整图也已用真实高德数据 + 模拟 LLM 跑通。

真实环境冒烟仍需你自己的 LLM Key：配置后在页面中用「北京 / 3 天 / 未来日期」跑一次，检查每天 2–4 个景点、交通行有真实距离/耗时、天气标注正确。

## 已知限制

- 高德免费 Key 有 QPS/日配额；代码用批量 `maps_distance`、固定关键词集合和 `CallBudget` 控制调用量，超限会降级但不编造数据。
- 高德预报一般只覆盖未来约 4 天；出行日期超出范围时**不做天气调整**，行程表会标注该日无预报。室内/室外判定基于 POI 名称与高德类型关键词，无法保证 100% 准确。
- 坐标系统一为 GCJ-02，仅使用高德返回值，不与其他地图坐标混用。
- 公交地铁路径规划工具（`maps_direction_transit_integrated`）当前未默认启用，如需要可在 `nodes.py` 的 `compute_routes` 中扩展。
