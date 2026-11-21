"""
Binance数据服务
"""
import asyncio
import re
import aiohttp
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
import pandas as pd
from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException

from ..config import settings, ProxyConfig
from ..utils.logger import get_logger, LoggerMixin
from .cache_service import cache_service, cached

# 1000X 杠杆合约命名（如 1000SHIBUSDT/10000SATSUSDT）：合约价格是现货名义量的倍数。
# 供应量目录按现货符号（SHIBUSDT）存流通量 cs，命中后按倍数折算，
# 保证 value = close × supply 的市值口径正确。
_LEVERAGED_SYMBOL_RE = re.compile(r'^(1000+)([A-Z0-9]{2,}USDT)$')


class BinanceService(LoggerMixin):
    """Binance数据服务"""
    
    def __init__(self):
        super().__init__()
        self.client = None
        self.session: Optional[aiohttp.ClientSession] = None
        # 不在初始化时连接API
        self.log_info("BinanceService初始化完成（延迟加载）")
    
    def _ensure_client(self):
        """确保客户端已初始化"""
        if self.client is None:
            try:
                self.client = Client(
                    api_key=settings.binance_api_key,
                    api_secret=settings.binance_api_secret
                )
                self.log_info("Binance客户端延迟初始化成功")
            except Exception as e:
                self.log_error("Binance客户端延迟初始化失败", error=str(e))
                raise
        return self.client

    async def _get_session(self) -> aiohttp.ClientSession:
        """获取异步HTTP会话（服务器部署无需代理）"""
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30)
            )
        
        return self.session
    
    async def close_session(self):
        """关闭HTTP会话"""
        if self.session and not self.session.closed:
            await self.session.close()
            self.log_info("HTTP会话已关闭")
    
    @cached("exchange_info", ttl=3600)  # 缓存1小时
    async def get_exchange_info(self) -> Dict:
        """获取交易所信息"""
        try:
            self.log_info("获取交易所信息...")
            client = self._ensure_client()
            exchange_info = client.futures_exchange_info()
            
            # 获取24小时价格统计
            tickers = {ticker['symbol']: ticker for ticker in client.futures_ticker()}
            
            # 过滤交易对
            symbols_info = []
            for symbol_info in exchange_info['symbols']:
                if (symbol_info['status'] == 'TRADING' and 
                    symbol_info['symbol'].endswith('USDT') and
                    symbol_info['symbol'] in tickers):
                    
                    ticker = tickers[symbol_info['symbol']]
                    # 交易量过滤
                    if float(ticker['quoteVolume']) >= 20000000:  # 2000万USDT
                        symbols_info.append({
                            'symbol': symbol_info['symbol'],
                            'pricePrecision': self._get_precision(symbol_info['filters'], 'PRICE_FILTER', 'tickSize'),
                            'quantityPrecision': self._get_precision(symbol_info['filters'], 'LOT_SIZE', 'stepSize'),
                            'volume24h': float(ticker['quoteVolume']),
                            'price': float(ticker['lastPrice'])
                        })
            
            self.log_info(f"过滤出 {len(symbols_info)} 个活跃交易对")
            return {
                'symbols': symbols_info,
                'serverTime': exchange_info['serverTime']
            }
            
        except (BinanceAPIException, BinanceRequestException) as e:
            self.log_error("获取交易所信息失败", error=str(e))
            raise
    
    @cached("products_info", ttl=3600)  # 缓存1小时
    async def get_products_info(self) -> Optional[Dict]:
        """获取产品信息（包含供应量）

        数据来自币安官网内部资产接口（bapi，未文档化，官方 API 无供应量字段）。
        失败时返回 None：cached 装饰器只缓存非 None 结果，
        下一轮调度（5 分钟后）自动重试，避免空结果污染 1 小时缓存。
        """
        try:
            self.log_info("获取产品信息...")
            client = self._ensure_client()
            products = client.get_products()

            # 创建供应量字典
            supply_dict = {}
            for product in products.get('data', []):
                if 'cs' in product and 's' in product:
                    supply_dict[product['s']] = product['cs']

            if not supply_dict:
                self.log_warning("获取供应量失败：接口返回 0 条有效供应量（bapi 可能已改版），本轮无币种可筛选")
                return None

            self.log_info(f"获取到 {len(supply_dict)} 个币种的供应量信息")
            return supply_dict

        except Exception as e:
            self.log_warning("获取供应量失败，本轮跳过币种筛选（下轮自动重试）", error=str(e))
            return None
    
    async def get_symbols_with_supply(self) -> Tuple[List[str], pd.DataFrame]:
        """获取包含供应量的交易对信息"""
        try:
            # 并发获取交易所信息和产品信息
            exchange_info, supply_dict = await asyncio.gather(
                self.get_exchange_info(),
                self.get_products_info()
            )
            
            # 合并数据
            symbols_data = []
            leveraged_mapped = []
            missing_symbols = []  # bapi 目录缺失的（含 1000X 中基础币也缺失的）
            for symbol_info in exchange_info['symbols']:
                symbol = symbol_info['symbol']
                supply = supply_dict.get(symbol)

                if supply is None:
                    # 1000X 命名兜底：如 1000SHIBUSDT → 现货 SHIBUSDT 的 cs ÷ 1000
                    m = _LEVERAGED_SYMBOL_RE.match(symbol)
                    if m:
                        base_supply = supply_dict.get(m.group(2))
                        if base_supply is not None:
                            supply = base_supply / int(m.group(1))
                            leveraged_mapped.append(symbol)
                        else:
                            missing_symbols.append(symbol)
                    else:
                        missing_symbols.append(symbol)

                if supply is not None:  # 只保留有供应量数据的币种
                    symbols_data.append({
                        'symbol': symbol,
                        'pricePrecision': symbol_info['pricePrecision'],
                        'quantityPrecision': symbol_info['quantityPrecision'],
                        'supply': supply,
                        'volume24h': symbol_info['volume24h'],
                        'price': symbol_info['price']
                    })

            # CoinGecko 兜底：为 bapi 目录缺失的币种补齐供应量（纯合约/Alpha 币）
            if missing_symbols:
                from .coingecko_service import coingecko_service  # 延迟导入
                try:
                    # 缺失合约符号 → 基础符号（1000X 去前缀），去重后查询
                    base_map = {}
                    for s in missing_symbols:
                        m = _LEVERAGED_SYMBOL_RE.match(s)
                        base_map.setdefault(m.group(2) if m else s, []).append(s)
                    cg_supply = await coingecko_service.get_supply_fallback(
                        list(base_map.keys())
                    )
                    resolved = []
                    for base, futures_syms in base_map.items():
                        base_supply = cg_supply.get(base)
                        if not base_supply or base_supply <= 0:
                            continue
                        for s in futures_syms:
                            m = _LEVERAGED_SYMBOL_RE.match(s)
                            multiplier = int(m.group(1)) if m else 1
                            info = next(x for x in exchange_info['symbols']
                                        if x['symbol'] == s)
                            symbols_data.append({
                                'symbol': s,
                                'pricePrecision': info['pricePrecision'],
                                'quantityPrecision': info['quantityPrecision'],
                                'supply': base_supply / multiplier,
                                'volume24h': info['volume24h'],
                                'price': info['price']
                            })
                        resolved.extend(futures_syms)
                    if resolved:
                        self.log_info(f"CoinGecko 兜底补齐 {len(resolved)} 个币种供应量",
                                      symbols=sorted(resolved))
                except Exception as e:
                    self.log_warning("CoinGecko 兜底失败（忽略，不阻断主流程）", error=str(e))

            df = pd.DataFrame(symbols_data)
            symbols_list = df['symbol'].tolist()

            if leveraged_mapped:
                self.log_info(f"1000X 杠杆命名映射补充 {len(leveraged_mapped)} 个币种",
                              symbols=leveraged_mapped)
            self.log_info(f"最终获取 {len(symbols_list)} 个有效交易对")
            return symbols_list, df
            
        except Exception as e:
            self.log_error("获取交易对信息失败", error=str(e))
            return [], pd.DataFrame()
    
    async def get_kline_data(self, symbol: str, interval: str = "1h", 
                           start_time: int = None, end_time: int = None, 
                           limit: int = 500) -> pd.DataFrame:
        """获取K线数据"""
        try:
            self.log_debug(f"获取 {symbol} K线数据", 
                          interval=interval, 
                          start_time=start_time, 
                          end_time=end_time, 
                          limit=limit)
            
            client = self._ensure_client()
            klines = client.futures_klines(
                symbol=symbol,
                interval=interval,
                startTime=start_time,
                endTime=end_time,
                limit=limit
            )
            
            if not klines:
                self.log_warning(f"{symbol} 未获取到K线数据")
                return pd.DataFrame()
            
            # 转换为DataFrame
            columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume', 
                      'end_time', 'amount', 'count', 'buy_volume', 'buy_amount', 'ignore']
            df = pd.DataFrame(klines, columns=columns)
            
            # 数据处理
            df['date'] = pd.to_datetime(pd.to_numeric(df['timestamp'], errors='coerce'), 
                                      unit='ms').dt.strftime('%Y-%m-%d %H:%M:%S')
            df['symbol'] = symbol
            
            # 选择需要的列并去重
            df = df[['timestamp', 'open', 'high', 'low', 'close', 'volume', 
                    'end_time', 'amount', 'count', 'buy_volume', 'buy_amount', 
                    'date', 'symbol']].drop_duplicates(subset=['timestamp'])
            
            # 转换数据类型
            numeric_columns = ['open', 'high', 'low', 'close', 'volume', 
                             'amount', 'count', 'buy_volume', 'buy_amount']
            for col in numeric_columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            
            self.log_debug(f"成功获取 {symbol} 数据", records=len(df))
            return df
            
        except (BinanceAPIException, BinanceRequestException) as e:
            self.log_error(f"获取 {symbol} K线数据失败", error=str(e))
            return pd.DataFrame()
    
    def _get_precision(self, filters: List[Dict], filter_type: str, key: str) -> int:
        """获取精度信息"""
        for f in filters:
            if f['filterType'] == filter_type:
                return self._count_decimals(f[key])
        return 0
    
    def _count_decimals(self, value_str: str) -> int:
        """计算小数位数"""
        if '.' in value_str:
            return len(value_str.split('.')[1].rstrip('0'))
        return 0
    
    async def health_check(self) -> bool:
        """健康检查"""
        try:
            client = self._ensure_client()
            server_time = client.get_server_time()
            return True
        except Exception as e:
            self.log_error("Binance服务健康检查失败", error=str(e))
            return False


# 全局Binance服务实例
binance_service = BinanceService()