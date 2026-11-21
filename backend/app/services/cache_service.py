"""
缓存服务

优先使用 Redis（配置了 REDIS_URL 且可连接时）；
未配置或连接失败时自动降级为进程内 TTL 缓存。
单实例部署（如平台免费套餐 1 app 模式）下，进程内缓存与 Redis 性能等价，
且省去一次网络往返。
"""
import json
import pickle
import time
import threading
from typing import Any, Optional
from functools import wraps
import hashlib

try:
    import redis.asyncio as redis
except ImportError:  # redis 未安装时同样可运行（进程内缓存兜底）
    redis = None

from ..config import settings
from ..utils.logger import get_logger

logger = get_logger(__name__)

# 进程内缓存容量上限（条），防止长期运行内存膨胀
LOCAL_CACHE_MAX_SIZE = 2048


class CacheService:
    """缓存服务类：Redis 可用时走 Redis，否则使用进程内 TTL 缓存"""

    def __init__(self):
        self.redis_client = None
        # 进程内降级缓存: key -> (expire_at, serialized_value)
        self._local_cache: dict = {}
        self._local_lock = threading.Lock()
        self.logger = get_logger(self.__class__.__name__)

    async def init_redis(self):
        """初始化Redis连接；未配置REDIS_URL时直接使用进程内缓存"""
        if not settings.redis_url or redis is None:
            self.logger.info("未配置REDIS_URL，使用进程内缓存")
            self.redis_client = None
            return
        try:
            self.redis_client = redis.from_url(settings.redis_url, decode_responses=False)
            await self.redis_client.ping()
            self.logger.info("缓存服务初始化成功(Redis)")
        except Exception as e:
            self.logger.error("缓存服务初始化失败，降级为进程内缓存", error=str(e))
            self.redis_client = None

    async def close(self):
        """关闭Redis连接"""
        if self.redis_client:
            await self.redis_client.close()
            self.logger.info("缓存服务连接已关闭")

    # ---------- 序列化辅助 ----------

    @staticmethod
    def _serialize(value: Any):
        if isinstance(value, (str, int, float)):
            return str(value)
        return pickle.dumps(value)

    @staticmethod
    def _deserialize(value: Any) -> Any:
        try:
            return pickle.loads(value)
        except Exception:
            return value.decode('utf-8') if isinstance(value, bytes) else value

    # ---------- 进程内缓存辅助 ----------

    def _local_get(self, key: str) -> Optional[Any]:
        with self._local_lock:
            item = self._local_cache.get(key)
            if item is None:
                return None
            expire_at, serialized = item
            if expire_at <= time.time():
                self._local_cache.pop(key, None)
                return None
        return self._deserialize(serialized)

    def _local_set(self, key: str, value: Any, ttl: int) -> bool:
        with self._local_lock:
            # 容量控制：先清理过期项，仍满则淘汰最旧的一条
            if len(self._local_cache) >= LOCAL_CACHE_MAX_SIZE:
                now = time.time()
                expired = [k for k, (exp, _) in self._local_cache.items() if exp <= now]
                for k in expired:
                    self._local_cache.pop(k, None)
                if len(self._local_cache) >= LOCAL_CACHE_MAX_SIZE:
                    oldest_key = min(self._local_cache, key=lambda k: self._local_cache[k][0])
                    self._local_cache.pop(oldest_key, None)
            self._local_cache[key] = (time.time() + ttl, self._serialize(value))
        return True

    def _local_delete(self, key: str) -> bool:
        with self._local_lock:
            return self._local_cache.pop(key, None) is not None

    def _local_exists(self, key: str) -> bool:
        with self._local_lock:
            item = self._local_cache.get(key)
            return bool(item and item[0] > time.time())

    def _local_clear_prefix(self, prefix: str) -> int:
        with self._local_lock:
            keys = [k for k in self._local_cache if k.startswith(prefix)]
            for k in keys:
                self._local_cache.pop(k, None)
            return len(keys)

    # ---------- 对外接口（与原版签名一致） ----------

    async def get(self, key: str) -> Optional[Any]:
        """获取缓存值"""
        if not self.redis_client:
            return self._local_get(key)

        try:
            value = await self.redis_client.get(key)
            if value is None:
                return None
            return self._deserialize(value)

        except Exception as e:
            self.logger.error("获取缓存失败", key=key, error=str(e))
            return None

    async def set(self, key: str, value: Any, ttl: int = None) -> bool:
        """设置缓存值"""
        ttl = ttl or settings.cache_ttl

        if not self.redis_client:
            return self._local_set(key, value, ttl)

        try:
            await self.redis_client.setex(key, ttl, self._serialize(value))
            return True

        except Exception as e:
            self.logger.error("设置缓存失败", key=key, error=str(e))
            return False

    async def delete(self, key: str) -> bool:
        """删除缓存"""
        if not self.redis_client:
            return self._local_delete(key)

        try:
            await self.redis_client.delete(key)
            return True
        except Exception as e:
            self.logger.error("删除缓存失败", key=key, error=str(e))
            return False

    async def exists(self, key: str) -> bool:
        """检查缓存是否存在"""
        if not self.redis_client:
            return self._local_exists(key)

        try:
            return await self.redis_client.exists(key) > 0
        except Exception as e:
            self.logger.error("检查缓存存在性失败", key=key, error=str(e))
            return False

    async def clear_pattern(self, pattern: str) -> int:
        """清除匹配模式的缓存

        进程内模式仅支持前缀匹配（Redis 通配符 '*' 取第一段作为前缀），
        对 'market_*'、'symbol_*' 等本项目的用法完全覆盖。
        """
        if not self.redis_client:
            return self._local_clear_prefix(pattern.split("*")[0])

        try:
            keys = await self.redis_client.keys(pattern)
            if keys:
                return await self.redis_client.delete(*keys)
            return 0
        except Exception as e:
            self.logger.error("清除模式缓存失败", pattern=pattern, error=str(e))
            return 0

    async def get_market_data(self, symbol: str = None) -> Optional[dict]:
        """获取市场数据缓存"""
        key = self._generate_key("market_data", symbol) if symbol else "market_data:all"
        return await self.get(key)

    async def set_market_data(self, data: dict, symbol: str = None, ttl: int = 60) -> bool:
        """设置市场数据缓存"""
        key = self._generate_key("market_data", symbol) if symbol else "market_data:all"
        return await self.set(key, data, ttl)

    async def get_metrics(self, timeframe: str = "4h") -> Optional[dict]:
        """获取指标缓存"""
        key = self._generate_key("metrics", timeframe)
        return await self.get(key)

    async def set_metrics(self, data: dict, timeframe: str = "4h", ttl: int = 60) -> bool:
        """设置指标缓存"""
        key = self._generate_key("metrics", timeframe)
        return await self.set(key, data, ttl)

    async def get_symbols(self) -> Optional[list]:
        """获取币种列表缓存"""
        return await self.get("symbols:list")

    async def set_symbols(self, symbols: list, ttl: int = 300) -> bool:
        """设置币种列表缓存"""
        return await self.set("symbols:list", symbols, ttl)

    def _generate_key(self, prefix: str, *args, **kwargs) -> str:
        """生成缓存键"""
        key_parts = [prefix]

        # 添加位置参数
        for arg in args:
            if isinstance(arg, (str, int, float)):
                key_parts.append(str(arg))
            else:
                key_parts.append(hashlib.md5(str(arg).encode()).hexdigest()[:8])

        # 添加关键字参数
        if kwargs:
            sorted_kwargs = sorted(kwargs.items())
            kwargs_str = json.dumps(sorted_kwargs, sort_keys=True)
            key_parts.append(hashlib.md5(kwargs_str.encode()).hexdigest()[:8])

        return ":".join(key_parts)


# 缓存装饰器（使用全局 cache_service 实例，
# 进程内缓存模式必须共享同一实例才能命中）
def cached(prefix: str, ttl: int = None):
    """缓存装饰器"""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # 生成缓存键
            cache_key = cache_service._generate_key(prefix, *args, **kwargs)

            # 尝试从缓存获取
            cached_result = await cache_service.get(cache_key)
            if cached_result is not None:
                logger.debug("缓存命中", key=cache_key)
                return cached_result

            # 执行函数
            result = await func(*args, **kwargs)

            # 存储到缓存
            if result is not None:
                await cache_service.set(cache_key, result, ttl or settings.cache_ttl)
                logger.debug("结果已缓存", key=cache_key)

            return result

        return wrapper
    return decorator


# 全局缓存服务实例
cache_service = CacheService()
