# 加密货币资金流向分析系统（单应用部署版）

基于 Binance U 本位合约行情的加密货币资金流向量化分析系统：自动采集 1 小时 K 线（含主动买卖量额），计算资金净流入、引力指标、资金效能等量化指标，通过 Web 仪表盘展示全市场概览与单币种分析。

本仓库是 [getcap](https://github.com/efanmood/getcap)（Vue3 + FastAPI + Redis + Nginx 四服务完整版）的**免费套餐单应用部署版**，专为 "1 App + 1 Database" 免费配额平台（如 uppcoder Spark 套餐）改造：

| 改造点 | 说明 |
|---|---|
| 单进程同源托管 | FastAPI 托管前端构建产物（静态资源 + SPA 回退），API / WebSocket / 页面共用 8000 端口 |
| 进程内缓存 | 不配置 `REDIS_URL` 自动降级为进程内 TTL 缓存（上限 2048 条 + LRU 淘汰），配置后走 Redis |
| 依赖精简 | 移除未使用依赖，兼容 Python 3.11 ~ 3.13，默认 SQLite、可选 PostgreSQL |

平台部署完整手册见 [README_DEPLOY.md](README_DEPLOY.md)。

## 功能特性

- **市场概览**：全市场资金流向指标（按 4h 净流入升序排列），涨跌 / 成交量排行统计
- **单币种分析**：K 线 + BOLL(20,2)、日内涨跌幅 / 振幅、4 小时滚动资金效能、净流入累计曲线
- **实时推送**：WebSocket 每分钟广播最新市场指标，数据更新后即时推送
- **全自动运行**：行情增量采集、数据库维护、缓存清理、健康检查四个定时任务
- **零配置可跑**：默认 SQLite + 进程内缓存，克隆后即可启动

## 系统原理

### 数据链路

```
Binance fapi ──1h K线（含主动买卖量额）──► 采集调度器 ──► SQLite / PostgreSQL
   │                                            （SQLAlchemy ORM，增量续传 + 去重）
   ├─ fapi 交易所信息（U本位合约筛选）                    │
   ├─ bapi 产品目录（流通供应量，主来源）                 ▼
   └─ CoinGecko（供应量兜底）                  指标计算（pandas，仅用已收盘K线）
                                                        │
                                                        ▼
                              进程内 TTL 缓存（可选 Redis） ──► REST /api/v1 + WebSocket
                                                                        │
                                                                        ▼
                                                   Vue 3 + Plotly 仪表盘（同源托管于 :8000）
```

### 币种筛选

进入分析池的合约需同时满足：

1. Binance U 本位合约且状态为 `TRADING`；
2. 24h 成交额 ≥ 2000 万 USDT；
3. 有流通供应量数据（来源见下）。运行时约覆盖 130+ 个币种。

### 流通供应量来源

币安官方 API 无供应量字段，代码按三级来源补齐（失败只告警、不阻断主流程）：

1. **币安 bapi 产品目录**（主来源）：官网未文档化的资产接口，直接给出流通量 `cs`；
2. **1000X 合约拆算**：`1000SHIBUSDT` 等按现货基础币种流通量 ÷ 倍数折算；
3. **CoinGecko 兜底**：先匹配市值前 1000 快照（24h 缓存），再用全量 coin 目录 + 批量 markets 接口按市值排名消歧；查不到的记 2 小时负缓存，避免反复触发限流。

### 核心指标定义

所有指标只用**已收盘**小时线（剔除当前小时"进行中"K 线），保证跨币种同一口径、不随整点前进度漂移。

| 指标 | 定义 | 含义 |
|------|------|------|
| `delta` | 单根K线：主动买额 − 主动卖额 | 该小时资金净流入 |
| `delta_4h` | 最近 4 根收盘K线 delta 之和 | 4 小时净流入（概览排序键） |
| `yinli` 引力 | Σ买入额 ÷ Σ(收盘价×流通量) × 1000 | 成交额占流通市值比例，衡量资金关注度 |
| `effect_delta` 资金效能 | delta_4h × price_change(4h) | 资金流入是否推动了价格 |
| `buy_effect` / `sell_effect` | 4h 主动买额（卖额）÷ \|price_change\| | 每 1% 涨跌幅消耗的主动买卖额；\|涨跌幅\| < 0.05% 时置空，避免比值爆炸 |
| `netflow_ratio` | delta_4h ÷ 最新流通市值 × 100 | 市值归一化净流入，跨市值可比 |
| `price_change` | 4 小时涨跌幅 | — |
| `volume_24h` | 最近 24 根收盘K线成交额之和 | 24 小时成交额 |

单币种分析额外计算：BOLL(20, 2)、日内涨跌幅 / 振幅、`delta` 累计曲线、4 小时滚动 `effect_delta`。滚动窗口未满产生的 NaN 统一转 JSON null（不填 0），前端从首个有效根开始绘制，避免把价格轴压缩到 0。

### 缓存与定时任务

| 缓存对象 | TTL |
|---|---|
| 市场指标 / 单币分析 | `CACHE_TTL`（代码默认 60s，.env.example 建议 300s） |
| 币种列表 | 300s |
| 交易所信息 / bapi 供应量 | 1h |
| CoinGecko 快照与目录 | 24h（负缓存 2h） |

| 定时任务 | 周期 | 动作 |
|---|---|---|
| 数据更新 | `DATA_UPDATE_INTERVAL` | 增量拉取K线（从最后时间戳续传，每币保留最近 500 根 ≈ 20.8 天）、更新币种与供应量、WebSocket 广播 |
| 数据库维护 | 每天 02:00 | 清理 30 天前数据 + VACUUM |
| 缓存清理 | 每小时 | 清理临时缓存键 |
| 健康检查 | 每 10 分钟 | 数据库连通性、最新数据时间 |

## 实现逻辑（模块划分）

```
getcap_free/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口：lifespan（建库→缓存→调度器→首次采集）、
│   │   │                        #   CORS/GZip/请求日志中间件、静态托管 + SPA 回退
│   │   ├── config.py            # pydantic-settings，全部配置来自环境变量/.env
│   │   ├── database.py          # ORM 模型（kline_data/symbols/system_logs）、WAL、30 天清理
│   │   ├── api/routes.py        # REST /api/v1/* 与 /api/v1/ws WebSocket 端点
│   │   ├── services/
│   │   │   ├── binance_service.py    # 行情/交易所信息/bapi 供应量 + 1000X 拆算
│   │   │   ├── coingecko_service.py  # CoinGecko 供应量兜底（两级匹配 + 负缓存）
│   │   │   ├── data_service.py       # 市场概览与单币分析指标计算
│   │   │   └── cache_service.py      # Redis / 进程内双模式缓存 + @cached 装饰器
│   │   ├── tasks/scheduler.py   # asyncio 调度循环（4 个定时任务）
│   │   ├── websocket/manager.py # 连接管理、订阅、心跳、市场数据推送
│   │   └── static/              # 前端构建产物（build_frontend.sh 生成，不入库）
│   └── run.py                   # uvicorn 启动脚本
├── frontend/                    # Vue 3 + TypeScript + Vite + Pinia + Element Plus + Plotly.js
│   └── src/
│       ├── components/          # MarketOverview.vue / SymbolAnalysis.vue
│       ├── stores/market.ts     # Pinia 状态管理（数据获取、WS 更新、排行统计）
│       └── services/            # api.ts（axios，相对路径 /api/v1）、websocket.ts（同源连接）
├── build_frontend.sh            # 一键构建：npm install → vite build → 拷贝到 backend/app/static/
└── tests/test_p0_market_metrics.py  # 指标口径单测（合成数据 + 手算精确断言，无需网络）
```

前后端交互：前端 axios 基础路径为相对路径 `/api/v1`（开发模式由 Vite 代理到 8000 端口），WebSocket 用 `window.location.host` 同源连接——生产环境前后端同源，天然无 CORS 问题。

## 部署方法

### 本地运行

```bash
# 1. 构建前端（需 Node.js 18+；可选，不构建则自动退回纯 API 模式）
bash build_frontend.sh

# 2. 配置环境
cd backend
cp .env.example .env           # 本地开发可将 DATABASE_URL 改为 sqlite:///./crypto_analyzer.db

# 3. 安装依赖（Python 3.11 ~ 3.13）
pip install -r requirements.txt

# 4. 启动单进程（API + WebSocket + 前端页面）
python run.py
```

访问地址：

- `http://localhost:8000/` — 仪表盘
- `http://localhost:8000/docs` — API 文档（`DEBUG=true` 时开放）
- `http://localhost:8000/ping` — 健康检查

首次启动会立即执行一次全量采集（100+ 币种 × 500 根K线），需要几分钟；之后按 `DATA_UPDATE_INTERVAL` 增量更新。

前端单独开发调试：

```bash
cd frontend && npm install && npm run dev   # http://localhost:3000，/api 由 Vite 代理到 8000
```

### Docker 单容器

```bash
bash build_frontend.sh                     # 先把前端构建进 backend/app/static/
docker build -t getcap-free ./backend
docker run -d -p 8000:8000 -v "$(pwd)/backend/data:/app/data" getcap-free
```

### 免费平台部署（1 App + 1 PostgreSQL）

以 uppcoder Spark 套餐（500 CPU 秒/天）为例，完整步骤与实例运维见 [README_DEPLOY.md](README_DEPLOY.md)：

1. 选 `FastAPI + PostgreSQL starter` 模板，代码指向本仓库；
2. 将平台分配的 PostgreSQL 连接串填入 `.env` 的 `DATABASE_URL`（`postgresql+psycopg2://...`），首次启动自动建表；
3. 建议 `DATA_UPDATE_INTERVAL=900`、`CACHE_TTL=300`（CPU 配额安全值）；
4. 平台启动器使用根目录 `requirements.txt`（pixi 预装环境仅需补 `aiohttp`）；
5. 部署后验证：前端页面出现 WebSocket 连接成功、容器可出网访问 `fapi.binance.com`。

### 关键环境变量（backend/.env）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | SQLite | 生产建议 PostgreSQL，按 URL 前缀自动适配方言 |
| `REDIS_URL` | 不配置 | 不配置即进程内缓存；配置则走 Redis |
| `DATA_UPDATE_INTERVAL` | 300 | 行情采集间隔（秒），免费套餐建议 ≥900 |
| `CACHE_TTL` | 60 | 市场指标 / 单币分析缓存 TTL（秒） |
| `DEBUG` | false | 生产关闭 `/docs` 与热重载 |
| `BINANCE_API_KEY` / `BINANCE_API_SECRET` | 空 | 可选：全部使用公开行情接口；限频或受限地区时可填 |
| `CG_API_KEY` | 空 | 可选：CoinGecko Demo Key，提升供应量兜底查询限额 |
| `WEBSOCKET_HEARTBEAT` | 30 | WebSocket 心跳间隔（秒） |

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/health` | 聚合健康检查（数据服务 / Binance / 数据库 / WebSocket） |
| GET | `/api/v1/symbols` | 币种列表 |
| GET | `/api/v1/market/overview` | 市场概览指标（按 delta_4h 升序） |
| GET | `/api/v1/symbol/{symbol}/analysis` | 单币分析数据（K线 + BOLL + 资金流，limit ≤ 1000） |
| POST | `/api/v1/data/update` | 手动触发数据更新 |
| GET / DELETE | `/api/v1/cache/stats` · `/api/v1/cache` | 缓存统计 / 清理 |
| GET | `/api/v1/stats` | 系统统计 |
| POST | `/api/v1/admin/maintenance` | 数据库维护（清理 + VACUUM） |
| WS | `/api/v1/ws` | 实时推送：`market_data` / `symbol_data` / `heartbeat`，支持 `subscribe` 订阅 |

## 测试

```bash
python tests/test_p0_market_metrics.py   # 市场指标口径单测（合成数据，无需网络与 API）
```

## 已知注意事项

- **Binance 出网**：容器内必须能访问 `fapi.binance.com`（K 线）与 `www.binance.com`（bapi 供应量），受限地区会采集失败。
- **bapi 为非官方接口**：供应量主来源未文档化，可能改版；改版后自动退化到 CoinGecko 兜底（日志出现 `bapi 可能已改版` 警告）。
- **SQLite 并发**：默认 SQLite 适合本地单人使用；生产并发读写下建议 PostgreSQL。
- **免费套餐 CPU**：部署后关注每日 CPU 用量，贴近上限时调大 `DATA_UPDATE_INTERVAL`。

## 许可证

[MIT](LICENSE)。仅供学习与研究使用，不构成任何投资建议。
