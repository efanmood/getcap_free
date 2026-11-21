"""
CoinGecko 供应量兜底服务

币安官方 API 无流通供应量字段，官网内部 bapi 接口（get_products）是主来源，
但纯合约/Alpha/代币化股票类（如 XMRUSDT、FARTCOINUSDT、NVDAUSDT）不在其
产品目录中。本服务用 CoinGecko 公开 API 为缺失币种补齐供应量：

- 一级：/coins/markets 拉取市值前 1000 名快照（缓存 24 小时），
  按 ticker 匹配、取市值排名最高的一条的 circulating_supply
- 二级（批量）：/coins/list 一次拿全量 id 目录（缓存 24 小时），按 ticker
  找出候选 coin id，再用 /coins/markets?ids=... 分批拉回 rank+supply 消歧。
  3~4 次 API 调用即可覆盖全部缺失币种，避免逐个 /search 触发限流（429）。

同名 ticker 消歧策略与快照一致：取市值排名（market_cap_rank）最高者。
负缓存：CoinGecko 也查不到的币种记 2 小时，避免每个更新周期反复查询。

所有失败只告警不抛出——兜底逻辑绝不阻断主流程。
可选配置 CG_API_KEY（CoinGecko Demo Key），填写后经 x_cg_demo_api_key 头提升限额。
"""
import asyncio
from typing import Dict, List, Optional

import aiohttp

from ..config import settings
from ..utils.logger import LoggerMixin
from .cache_service import cache_service, cached

# 市值快照页数：250/页 × 4 页 = 前 1000 名，覆盖绝大多数有 2000 万 USDT
# 日成交量的币种（成交量与市值排名强相关）
_MARKET_PAGES = 4
_PER_PAGE = 250
_PAGE_INTERVAL = 2.5          # 页间限速（秒）
_BATCH_SIZE = 100             # markets?ids= 每批 id 数
_BATCH_INTERVAL = 3.0         # 批间限速（秒）
_SUPPLY_TTL = 86400           # 供应量缓存 24h（流通量变化缓慢）
_NOT_FOUND_TTL = 7200         # 负缓存 2h：CoinGecko 也查不到的币种


class CoinGeckoService(LoggerMixin):
    """CoinGecko 供应量兜底"""

    def __init__(self):
        super().__init__()
        self.session: Optional[aiohttp.ClientSession] = None
        self.log_info("CoinGeckoService初始化完成（延迟加载）")

    async def _get_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            headers = {}
            if settings.coingecko_api_key:
                headers["x_cg_demo_api_key"] = settings.coingecko_api_key
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30),
                headers=headers,
            )
        return self.session

    async def close_session(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def _get_json(self, url: str, params: Dict = None) -> Optional[object]:
        """GET 请求，失败重试一次（应对偶发 429/网络抖动），失败返回 None"""
        session = await self._get_session()
        for attempt in (1, 2):
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status == 200:
                        return await resp.json()
                    self.log_warning(f"CoinGecko请求失败 status={resp.status}",
                                     url=url, attempt=attempt)
            except Exception as e:
                self.log_warning("CoinGecko请求异常", url=url, attempt=attempt, error=str(e))
            if attempt == 1:
                await asyncio.sleep(5)
        return None

    @cached("cg_markets_top1000", ttl=86400)  # 市值快照缓存 24h
    async def get_top_markets(self) -> Optional[Dict[str, float]]:
        """拉取市值前 1000 名快照，返回 {ticker小写: 流通供应量}

        同名 ticker 取市值排名最高的一条。
        全部页失败时返回 None：cached 装饰器不缓存 None，
        避免把空快照毒化进 24h 缓存（下轮 5 分钟后自动重试）。
        """
        supply_by_ticker: Dict[str, float] = {}
        rank_by_ticker: Dict[str, Optional[int]] = {}
        pages_ok = 0
        for page in range(1, _MARKET_PAGES + 1):
            data = await self._get_json(
                "https://api.coingecko.com/api/v3/coins/markets",
                {"vs_currency": "usd", "order": "market_cap_desc",
                 "per_page": _PER_PAGE, "page": page},
            )
            if not isinstance(data, list):
                self.log_warning("CoinGecko市值快照页获取失败", page=page)
                break
            pages_ok += 1
            for coin in data:
                ticker = (coin.get("symbol") or "").lower()
                supply = coin.get("circulating_supply")
                if not ticker or not supply or supply <= 0:
                    continue
                rank = coin.get("market_cap_rank")
                prev_rank = rank_by_ticker.get(ticker)
                if ticker not in rank_by_ticker or (rank or 10**9) < (prev_rank or 10**9):
                    supply_by_ticker[ticker] = float(supply)
                    rank_by_ticker[ticker] = rank
            await asyncio.sleep(_PAGE_INTERVAL)
        if pages_ok == 0:
            self.log_warning("CoinGecko市值快照全部页失败，本轮不缓存结果")
            return None
        self.log_info(f"CoinGecko市值快照获取完成，覆盖 {len(supply_by_ticker)} 个 ticker")
        return supply_by_ticker

    @cached("cg_coin_list", ttl=86400)  # 全量目录缓存 24h
    async def get_coin_list(self) -> Optional[Dict[str, List[str]]]:
        """全量 coin 目录（~1.5 万条），返回 {ticker小写: [coin_id, ...]}

        获取失败返回 None（不写缓存，下轮重试）。
        """
        data = await self._get_json("https://api.coingecko.com/api/v3/coins/list")
        if not isinstance(data, list):
            self.log_warning("CoinGecko coins/list 获取失败，本轮不缓存结果")
            return None
        mapping: Dict[str, List[str]] = {}
        for c in data:
            ticker = (c.get("symbol") or "").lower()
            if ticker and c.get("id"):
                mapping.setdefault(ticker, []).append(c["id"])
        self.log_info(f"CoinGecko全量目录获取完成，覆盖 {len(mapping)} 个 ticker")
        return mapping

    async def _resolve_supply_by_ids(self, ids: List[str]) -> Dict[str, Dict]:
        """按候选 id 分批拉 markets，返回 {coin_id: {rank, supply}}"""
        out: Dict[str, Dict] = {}
        for i in range(0, len(ids), _BATCH_SIZE):
            batch = ids[i:i + _BATCH_SIZE]
            data = await self._get_json(
                "https://api.coingecko.com/api/v3/coins/markets",
                {"vs_currency": "usd", "ids": ",".join(batch)},
            )
            if isinstance(data, list):
                for c in data:
                    sup = c.get("circulating_supply")
                    if sup and sup > 0:
                        out[c["id"]] = {
                            "rank": c.get("market_cap_rank") or 10**9,
                            "supply": float(sup),
                        }
            await asyncio.sleep(_BATCH_INTERVAL)
        return out

    async def get_supply_fallback(self, base_symbols: List[str]) -> Dict[str, float]:
        """为缺失供应量的基础币种（如 'XMRUSDT'）查询流通供应量

        一级快照匹配 → 二级批量目录消歧。只返回查到的部分，失败不抛出。
        """
        if not base_symbols:
            return {}
        result: Dict[str, float] = {}
        try:
            # 1) 逐币 24h 缓存命中检查（含负缓存）
            # 注意：cache_service 会把数字序列化成字符串存取，必须强制转 float，
            # 否则 v > 0 的数值比较在缓存命中后抛 TypeError（str vs int），
            # 整个兜底被 except 吞掉返回空——正是线上"下拉框缺币种"的根因。
            missing: List[str] = []
            for b in base_symbols:
                v = await cache_service.get(f"cg_supply:{b}")
                if v is None:
                    missing.append(b)
                    continue
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    missing.append(b)
                    continue
                if v > 0:
                    result[b] = v
            if not missing:
                return result

            # 2) 一级：top1000 快照匹配（快照失败为 None 时跳过，走二级目录）
            snapshot = await self.get_top_markets()
            still: List[str] = []
            for b in missing:
                ticker = b[:-4].lower() if b.endswith("USDT") else b.lower()
                s = snapshot.get(ticker) if snapshot else None
                if s and s > 0:
                    result[b] = s
                    await cache_service.set(f"cg_supply:{b}", s, _SUPPLY_TTL)
                else:
                    still.append(b)
            if not still:
                return result

            # 3) 二级：全量目录找候选 id，批量拉 markets 按 rank 消歧
            coin_list = await self.get_coin_list()
            candidates: Dict[str, tuple] = {}  # base -> (ticker, ids)
            no_candidate: List[str] = []
            all_ids: List[str] = []
            for b in still:
                ticker = b[:-4].lower() if b.endswith("USDT") else b.lower()
                ids = coin_list.get(ticker, [])
                if ids:
                    candidates[b] = (ticker, ids)
                    all_ids.extend(ids)
                else:
                    no_candidate.append(b)

            resolved = {}
            if all_ids:
                details = await self._resolve_supply_by_ids(all_ids)
                for b, (ticker, ids) in candidates.items():
                    best_id, best_rank = None, 10**9
                    for cid in ids:
                        d = details.get(cid)
                        if d and d["rank"] < best_rank:
                            best_id, best_rank = cid, d["rank"]
                    if best_id:
                        resolved[b] = details[best_id]["supply"]

            for b, s in resolved.items():
                result[b] = s
                await cache_service.set(f"cg_supply:{b}", s, _SUPPLY_TTL)
            for b in no_candidate:
                await cache_service.set(f"cg_supply:{b}", -1.0, _NOT_FOUND_TTL)

            if resolved:
                self.log_info(f"CoinGecko批量目录消歧补齐 {len(resolved)} 个",
                              symbols=sorted(resolved))
            if no_candidate:
                self.log_info("CoinGecko目录无候选（负缓存 2h）", symbols=no_candidate)
        except Exception as e:
            self.log_warning("CoinGecko兜底查询失败（忽略，不阻断主流程）", error=str(e))
        return result


# 全局 CoinGecko 服务实例
coingecko_service = CoinGeckoService()
