"""
数据处理服务
"""
import asyncio
import time
from typing import List, Dict, Optional
from datetime import datetime, timedelta
import pandas as pd
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, text

from ..database import get_db_context, KlineData, Symbol
from ..utils.logger import get_logger, LoggerMixin
from .cache_service import cache_service, cached
# 延迟导入binance_service以避免循环导入


class DataService(LoggerMixin):
    """数据处理服务"""
    
    def __init__(self):
        super().__init__()
    
    async def update_symbols_data(self) -> bool:
        """更新币种数据"""
        try:
            from .binance_service import binance_service  # 延迟导入
            self.log_info("开始更新币种数据...")
            
            # 获取币种信息
            symbols_list, symbols_df = await binance_service.get_symbols_with_supply()
            
            if symbols_df.empty:
                self.log_error("获取币种信息失败")
                return False
            
            # 更新数据库
            with get_db_context() as db:
                # 批量更新币种信息
                for _, row in symbols_df.iterrows():
                    symbol_obj = db.query(Symbol).filter(Symbol.symbol == row['symbol']).first()
                    
                    if symbol_obj:
                        # 更新现有记录
                        symbol_obj.price_precision = int(row['pricePrecision'])
                        symbol_obj.quantity_precision = int(row['quantityPrecision'])
                        symbol_obj.supply = float(row['supply'])
                        symbol_obj.updated_at = datetime.utcnow()
                    else:
                        # 创建新记录
                        symbol_obj = Symbol(
                            symbol=row['symbol'],
                            price_precision=int(row['pricePrecision']),
                            quantity_precision=int(row['quantityPrecision']),
                            supply=float(row['supply'])
                        )
                        db.add(symbol_obj)
                
                db.commit()
            
            # 更新缓存
            await cache_service.set_symbols(symbols_list, ttl=300)
            
            self.log_info(f"币种数据更新完成", count=len(symbols_list))
            return True
            
        except Exception as e:
            self.log_error("更新币种数据失败", error=str(e))
            return False
    
    async def update_kline_data(self, symbols: List[str] = None) -> bool:
        """更新K线数据"""
        try:
            if not symbols:
                # 从数据库获取活跃币种
                with get_db_context() as db:
                    symbols = [s.symbol for s in db.query(Symbol).filter(Symbol.status == 'ACTIVE').all()]
            
            if not symbols:
                self.log_warning("没有找到需要更新的币种")
                return False
            
            self.log_info(f"开始更新K线数据", symbols_count=len(symbols))
            
            # 并发更新数据
            semaphore = asyncio.Semaphore(5)  # 限制并发数
            tasks = [self._update_symbol_kline(symbol, semaphore) for symbol in symbols]
            
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # 统计结果
            success_count = sum(1 for r in results if r is True)
            error_count = len(results) - success_count
            
            self.log_info(f"K线数据更新完成", 
                         success=success_count, 
                         errors=error_count, 
                         total=len(symbols))
            
            return success_count > 0
            
        except Exception as e:
            self.log_error("更新K线数据失败", error=str(e))
            return False
    
    async def _update_symbol_kline(self, symbol: str, semaphore: asyncio.Semaphore) -> bool:
        """更新单个币种的K线数据"""
        async with semaphore:
            try:
                # 获取最新时间戳
                with get_db_context() as db:
                    last_record = db.query(KlineData).filter(
                        KlineData.symbol == symbol
                    ).order_by(desc(KlineData.timestamp)).first()
                    
                    last_timestamp = last_record.timestamp if last_record else None
                    
                    # 获取币种供应量
                    symbol_obj = db.query(Symbol).filter(Symbol.symbol == symbol).first()
                    supply = symbol_obj.supply if symbol_obj else 0.0
                
                # 获取新数据
                from .binance_service import binance_service  # 延迟导入
                start_time = (last_timestamp - 3600000) if last_timestamp else None
                klines_df = await binance_service.get_kline_data(
                    symbol=symbol,
                    interval="1h",
                    start_time=start_time,
                    limit=500
                )
                
                if klines_df.empty:
                    self.log_warning(f"{symbol} 未获取到新数据")
                    return False
                
                # 处理数据
                kline_records = []
                for _, row in klines_df.iterrows():
                    close = float(row['close'])
                    amount = float(row['amount'])
                    buy_amount = float(row['buy_amount'])
                    sell_amount = amount - buy_amount
                    
                    kline_records.append(KlineData(
                        symbol=symbol,
                        timestamp=int(row['timestamp']),
                        open=float(row['open']),
                        high=float(row['high']),
                        low=float(row['low']),
                        close=close,
                        volume=float(row['volume']),
                        end_time=int(row['end_time']),
                        amount=amount,
                        count=int(row['count']),
                        buy_volume=float(row['buy_volume']),
                        buy_amount=buy_amount,
                        date=str(row['date']),
                        supply=supply,
                        value=close * supply,
                        sell_amount=sell_amount,
                        delta=buy_amount - sell_amount
                    ))
                
                # 批量插入数据库
                with get_db_context() as db:
                    # 删除重复数据
                    timestamps = [r.timestamp for r in kline_records]
                    db.query(KlineData).filter(
                        KlineData.symbol == symbol,
                        KlineData.timestamp.in_(timestamps)
                    ).delete(synchronize_session=False)
                    
                    # 插入新数据
                    db.bulk_save_objects(kline_records)
                    
                    # 清理旧数据，只保留最近500条
                    subquery = db.query(KlineData.timestamp).filter(
                        KlineData.symbol == symbol
                    ).order_by(desc(KlineData.timestamp)).limit(500).subquery()
                    
                    db.query(KlineData).filter(
                        KlineData.symbol == symbol,
                        ~KlineData.timestamp.in_(subquery)
                    ).delete(synchronize_session=False)
                
                self.log_debug(f"{symbol} K线数据更新完成", records=len(kline_records))
                return True
                
            except Exception as e:
                self.log_error(f"更新 {symbol} K线数据失败", error=str(e))
                return False
    
    @cached("market_metrics", ttl=60)
    async def calculate_market_metrics(self) -> Dict:
        """计算市场指标

        P0-1: 只用已收盘小时线（剔除当前小时未收盘的"进行中"K 线），
        避免整点前指标随当前小时进度漂移，保证跨币种同一口径。
        P0-2: buy_effect/sell_effect 分母改用 |price_change|，消除负值语义反转；
        |涨跌幅| 过小时比值爆炸，置 None（JSON null）。
        P0-3: 新增 netflow_ratio = 4h 净流入 ÷ 当前流通市值 × 100，跨币可比。
        所有指标（含 current_price/volume_24h）统一基于已收盘数据。
        """
        try:
            self.log_info("开始计算市场指标...")

            with get_db_context() as db:
                # 获取所有活跃币种
                symbols = db.query(Symbol).filter(Symbol.status == 'ACTIVE').all()

                if not symbols:
                    return {}

                # 当前小时起点（UTC 毫秒）：timestamp >= 该值的是进行中 K 线。
                # 用 time.time() 取真实 epoch；datetime.utcnow().timestamp()
                # 会把 naive 时间按本地时区解释，服务器非 UTC 时会算错。
                current_hour_start_ms = int(time.time() // 3600) * 3600 * 1000

                metrics_data = []

                for symbol_obj in symbols:
                    symbol = symbol_obj.symbol

                    # 获取最近的K线数据（多取 1 根用于剔除进行中 K 线）
                    klines = db.query(KlineData).filter(
                        KlineData.symbol == symbol
                    ).order_by(desc(KlineData.timestamp)).limit(201).all()

                    # P0-1: 只保留已收盘小时线
                    klines = [k for k in klines if k.timestamp < current_hour_start_ms]

                    if len(klines) < 4:
                        continue

                    # 计算指标
                    recent_4h = klines[:4]

                    # 价格变化（最近收盘价 vs 4 小时前收盘价）
                    price_change = 0
                    if klines[3].close != 0:
                        price_change = 100 * (klines[0].close - klines[3].close) / klines[3].close

                    # 4小时资金流入
                    delta_4h = sum(k.delta for k in recent_4h)

                    # 4小时总价值
                    total_value_4h = sum(k.value for k in recent_4h)

                    # 引力指标
                    yinli = 0
                    if total_value_4h != 0:
                        yinli = sum(k.buy_amount for k in recent_4h) / total_value_4h

                    # 资金效能
                    effect_delta = delta_4h * price_change if price_change != 0 else 0

                    # P0-2: 买入/卖出效果（每 1% 价格变动的主动买/卖额，恒为正，
                    # 按涨跌方向自行解读：涨势中 buy_effect=拉升成本、sell_effect=抛压；
                    # 跌势中 buy_effect=抄底强度、sell_effect=砸盘强度）
                    total_buy_4h = sum(k.buy_amount for k in recent_4h)
                    total_sell_4h = sum(k.sell_amount for k in recent_4h)
                    if abs(price_change) >= 0.05:
                        buy_effect = total_buy_4h / abs(price_change)
                        sell_effect = total_sell_4h / abs(price_change)
                    else:
                        buy_effect = None
                        sell_effect = None

                    # P0-3: 市值归一化净流（%）
                    market_cap = klines[0].value if klines[0].value else 0
                    netflow_ratio = delta_4h / market_cap * 100 if market_cap else None

                    metrics_data.append({
                        'symbol': symbol,
                        'yinli': yinli * 1000,  # 放大1000倍显示
                        'delta_4h': delta_4h,
                        'effect_delta': effect_delta,
                        'buy_effect': buy_effect,
                        'sell_effect': sell_effect,
                        'netflow_ratio': netflow_ratio,
                        'price_change': price_change,
                        'current_price': klines[0].close,
                        'volume_24h': sum(k.amount for k in klines[:24]) if len(klines) >= 24 else 0
                    })

                # 按delta_4h排序
                metrics_data.sort(key=lambda x: x['delta_4h'])
                
                result = {
                    'metrics': metrics_data,
                    'timestamp': datetime.utcnow().isoformat(),
                    'total_symbols': len(metrics_data)
                }
                
                self.log_info(f"市场指标计算完成", symbols_count=len(metrics_data))
                return result
                
        except Exception as e:
            self.log_error("计算市场指标失败", error=str(e))
            return {}
    
    @cached("symbol_analysis", ttl=60)
    async def get_symbol_analysis(self, symbol: str, limit: int = 200) -> Dict:
        """获取单币种分析数据"""
        try:
            self.log_info(f"获取 {symbol} 分析数据")
            
            with get_db_context() as db:
                # 获取K线数据
                klines = db.query(KlineData).filter(
                    KlineData.symbol == symbol
                ).order_by(desc(KlineData.timestamp)).limit(limit).all()
                
                if not klines:
                    return {}
                
                # 转换为DataFrame进行计算
                data = []
                for k in reversed(klines):  # 按时间正序
                    data.append({
                        'timestamp': k.timestamp,
                        'date': k.date,
                        'open': k.open,
                        'high': k.high,
                        'low': k.low,
                        'close': k.close,
                        'volume': k.volume,
                        'amount': k.amount,
                        'buy_amount': k.buy_amount,
                        'sell_amount': k.sell_amount,
                        'delta': k.delta
                    })
                
                df = pd.DataFrame(data)
                
                # 计算技术指标
                df['delta_cumsum'] = df['delta'].cumsum()
                df['change_pct'] = ((df['close'] - df['open']) / df['open'] * 100).round(2)
                df['amplitude'] = ((df['high'] - df['low']) / df['low'] * 100).round(2)
                
                # 计算BOLL指标
                period = 20
                std_multiplier = 2
                df['boll_mid'] = df['close'].rolling(window=period).mean()
                df['std'] = df['close'].rolling(window=period).std()
                df['boll_up'] = df['boll_mid'] + (df['std'] * std_multiplier)
                df['boll_low'] = df['boll_mid'] - (df['std'] * std_multiplier)
                
                # 计算资金效能
                df['price_change'] = df['close'].pct_change(periods=4) * 100
                df['rolling_delta'] = df['delta'].rolling(window=4).sum()
                df['effect_delta'] = df['rolling_delta'] * df['price_change']
                
                # 转换为前端需要的格式
                # 注意：不能用 fillna(0)——BOLL 前 19 根、price_change/effect_delta
                # 前 4 根是滚动窗口的固有 NaN，填 0 会被画到 Y=0，
                # 把价格面板的轴从 ~60k 拽到 0，价格/BOLL 被压成一条线。
                # 转 JSON null，前端 Plotly 渲染为空隙（指标从首个有效根开始）。
                records = df.to_dict('records')
                for r in records:
                    for key, v in r.items():
                        if isinstance(v, float) and pd.isna(v):
                            r[key] = None

                result = {
                    'symbol': symbol,
                    'data': records,
                    'timestamp': datetime.utcnow().isoformat(),
                    'total_records': len(df)
                }
                
                self.log_info(f"{symbol} 分析数据获取完成", records=len(df))
                return result
                
        except Exception as e:
            self.log_error(f"获取 {symbol} 分析数据失败", error=str(e))
            return {}
    
    async def get_symbols_list(self) -> List[str]:
        """获取币种列表"""
        try:
            # 先尝试从缓存获取
            cached_symbols = await cache_service.get_symbols()
            if cached_symbols:
                return cached_symbols
            
            # 从数据库获取
            with get_db_context() as db:
                symbols = [s.symbol for s in db.query(Symbol).filter(Symbol.status == 'ACTIVE').all()]
            
            # 更新缓存
            if symbols:
                await cache_service.set_symbols(symbols, ttl=300)
            
            return symbols
            
        except Exception as e:
            self.log_error("获取币种列表失败", error=str(e))
            return []
    
    async def health_check(self) -> Dict:
        """数据服务健康检查"""
        try:
            with get_db_context() as db:
                # 检查数据库连接（SQLAlchemy 2.x 要求文本 SQL 显式用 text() 包装）
                db.execute(text("SELECT 1"))
                
                # 统计数据
                symbols_count = db.query(Symbol).count()
                klines_count = db.query(KlineData).count()
                
                # 检查最新数据时间
                latest_kline = db.query(KlineData).order_by(desc(KlineData.timestamp)).first()
                latest_time = None
                if latest_kline:
                    latest_time = datetime.fromtimestamp(latest_kline.timestamp / 1000).isoformat()
                
                return {
                    'status': 'healthy',
                    'symbols_count': symbols_count,
                    'klines_count': klines_count,
                    'latest_data_time': latest_time,
                    'timestamp': datetime.utcnow().isoformat()
                }
                
        except Exception as e:
            self.log_error("数据服务健康检查失败", error=str(e))
            return {
                'status': 'unhealthy',
                'error': str(e),
                'timestamp': datetime.utcnow().isoformat()
            }


# 全局数据服务实例
data_service = DataService()