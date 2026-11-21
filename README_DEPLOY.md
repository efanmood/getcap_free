# getcap_free — 免费套餐单应用部署版

将 `getcap` 项目改造为 **1 App + 1 PostgreSQL** 形态，适配平台免费套餐（Spark）配额：

| 免费配额 | 原方案占用 | 本方案占用 |
|------|------|------|
| Apps: 1 | 2（前端+后端） | **1**（FastAPI 同源托管前端） |
| Databases: 1 | 2（PostgreSQL+Valkey） | **1**（PostgreSQL） |
| CPU 500秒/天 | — | 采集间隔调至 15 分钟 |
| 内存 2 GB / 磁盘 2 GB | — | 单容器约 400–600 MB，余量充足 |

## 与原版的差异（其余代码未动）

1. **前端静态托管进后端** — `backend/app/main.py`：构建产物放 `backend/app/static/`，FastAPI 挂载 `/assets` + SPA 回退；未构建前端时根路径仍返回服务信息（纯后端开发模式不受影响）。
2. **进程内缓存替代 Valkey** — `backend/app/services/cache_service.py`：不配 `REDIS_URL` 时自动降级为进程内 TTL 缓存（带容量上限 2048 条、过期清理、LRU 淘汰）。单实例下性能与 Redis 等价，还省一次网络往返。`cached` 装饰器改为共享全局实例（原实现每次新建实例，进程内模式下永远无法命中）。
3. **Redis 相关配置可选化** — `config.py` 的 `redis_url` 默认 `None`，`database.py` 跳过初始化。
4. **依赖精简** — 移除未使用的 `aioredis`（与 `redis` 包冲突）、`python-socketio`、`asyncio-mqtt`、`python-jose`、`passlib`、`aiofiles`、`python-multipart`；新增 `psycopg2-binary`。
5. **前端无需改动** — `api.ts` 本就是相对路径 `/api/v1`，`websocket.ts` 本就用 `window.location.host` 同源连接。

## 本地构建与运行

```bash
# 1. 构建前端并打包进后端
bash build_frontend.sh

# 2. 配置环境
cd backend
cp .env.example .env          # 本地开发可先用 SQLite
pip install -r requirements.txt

# 3. 启动（单进程：API + WebSocket + 前端页面）
python run.py
# 访问 http://localhost:8000/         → 前端页面
# 访问 http://localhost:8000/docs     → API 文档（DEBUG=true 时）
# 访问 http://localhost:8000/ping     → 健康检查
```

## 平台部署步骤（免费套餐）

1. **模板**：选 `FastAPI + PostgreSQL starter`（正好 1 app + 1 database，不超限），把 backend 代码指向本仓库的 `backend/` 目录（或整仓库 + 修改启动命令）。
2. **数据库**：部署后从平台 PostgreSQL 组件页拿到连接串，填入 `.env` 的 `DATABASE_URL`（格式 `postgresql+psycopg2://user:pass@host:5432/dbname`）。首次启动 `init_database()` 自动建表。
3. **启动命令**：`pip install -r requirements.txt && python run.py`（或沿用平台 starter 的默认命令，指向 `app.main:app`）。
4. **WebSocket**：本应用在 `/api/v1/ws` 提供 WebSocket；部署后打开前端页面确认控制台出现「WebSocket连接已建立」。
5. **验证 Binance 出网**：容器内需能访问 `fapi.binance.com`；若平台出口受限，K 线拉取会失败，这是任何平台都要先验证的一点。

## 关键环境变量（backend/.env）

| 变量 | 建议值 | 说明 |
|------|------|------|
| `DATA_UPDATE_INTERVAL` | `900` | 采集间隔（秒）。500 CPU秒/天配额下的安全值；CPU 余量足可回调至 300 |
| `CACHE_TTL` | `300` | 市场概览等重计算结果的复用窗口（秒） |
| `DEBUG` | `false` | 生产关闭 /docs 与热重载 |
| `REDIS_URL` | 留空 | 留空即进程内缓存；如平台以后允许加 Valkey 再配 |

## CPU 预算参考（500 秒/天）

- 数据采集：~100 币种 × 96 次/天（15 分钟间隔）≈ 150–250 CPU 秒
- 指标计算：按需触发 + 5 分钟进程内缓存 ≈ 50–100 CPU 秒
- 部署后第一天观察平台 Usage 面板，贴近上限就把 `DATA_UPDATE_INTERVAL` 调大

## 已知取舍

- 重新部署后进程内缓存清空，首个请求需重新计算（几百毫秒）
- 不支持多实例水平扩展（免费套餐本就单实例，用不上）
- 无独立 CDN/前端容器（个人仪表盘流量下无感）
