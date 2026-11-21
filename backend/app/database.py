"""
数据库连接和模型定义
"""
from sqlalchemy import create_engine, Column, Integer, BigInteger, String, Float, DateTime, Text, Index, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from contextlib import contextmanager
from typing import Generator
import redis.asyncio as redis
from datetime import datetime

from .config import settings, DatabaseConfig
from .utils.logger import get_logger

logger = get_logger(__name__)

# 数据库引擎
engine = create_engine(
    DatabaseConfig.get_database_url(),
    **DatabaseConfig.get_engine_kwargs()
)

# 会话工厂
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 基础模型类
Base = declarative_base()

# Redis连接
redis_client = None


class KlineData(Base):
    """K线数据模型"""
    __tablename__ = "kline_data"
    
    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(20), nullable=False, index=True)
    # 毫秒级时间戳超出 int4 范围，必须用 BigInteger
    # （SQLite 不校验所以原版未暴露，PostgreSQL 会报 NumericValueOutOfRange）
    timestamp = Column(BigInteger, nullable=False, index=True)
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Float, nullable=False)
    end_time = Column(BigInteger, nullable=False)
    amount = Column(Float, nullable=False)
    count = Column(Integer, nullable=False)
    buy_volume = Column(Float, nullable=False)
    buy_amount = Column(Float, nullable=False)
    date = Column(String(20), nullable=False)
    supply = Column(Float)
    value = Column(Float)
    sell_amount = Column(Float)
    delta = Column(Float)
    
    # 复合索引
    __table_args__ = (
        Index('idx_symbol_timestamp', 'symbol', 'timestamp'),
        Index('idx_timestamp', 'timestamp'),
        Index('idx_date', 'date'),
    )


class Symbol(Base):
    """币种信息模型"""
    __tablename__ = "symbols"
    
    symbol = Column(String(20), primary_key=True)
    price_precision = Column(Integer, nullable=False)
    quantity_precision = Column(Integer, nullable=False)
    supply = Column(Float)
    status = Column(String(10), default="ACTIVE")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SystemLog(Base):
    """系统日志模型"""
    __tablename__ = "system_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    level = Column(String(10), nullable=False, index=True)
    message = Column(Text, nullable=False)
    module = Column(String(50), index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    extra_data = Column(Text)  # JSON格式的额外数据


async def init_redis():
    """初始化Redis连接（未配置REDIS_URL时跳过）"""
    global redis_client
    if not settings.redis_url:
        redis_client = None
        logger.info("未配置REDIS_URL，跳过Redis初始化")
        return
    try:
        redis_client = redis.from_url(settings.redis_url, decode_responses=True)
        await redis_client.ping()
        logger.info("Redis连接成功", redis_url=settings.redis_url)
    except Exception as e:
        logger.error("Redis连接失败", error=str(e))
        redis_client = None


async def close_redis():
    """关闭Redis连接"""
    global redis_client
    if redis_client:
        await redis_client.close()
        logger.info("Redis连接已关闭")


def init_database():
    """初始化数据库"""
    try:
        # 创建所有表
        Base.metadata.create_all(bind=engine)
        logger.info("数据库初始化成功")
        
        # 设置SQLite优化参数
        if "sqlite" in settings.database_url:
            with engine.connect() as conn:
                conn.execute(text("PRAGMA journal_mode=WAL"))
                conn.execute(text("PRAGMA synchronous=NORMAL"))
                conn.execute(text("PRAGMA cache_size=-8000"))  # 8MB缓存
                conn.execute(text("PRAGMA temp_store=MEMORY"))
                conn.commit()
                logger.info("SQLite优化参数设置完成")
                
    except Exception as e:
        logger.error("数据库初始化失败", error=str(e))
        raise


def get_db() -> Generator[Session, None, None]:
    """获取数据库会话"""
    db = SessionLocal()
    try:
        yield db
    except Exception as e:
        logger.error("数据库会话错误", error=str(e))
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def get_db_context():
    """数据库上下文管理器"""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception as e:
        logger.error("数据库事务错误", error=str(e))
        db.rollback()
        raise
    finally:
        db.close()


class DatabaseManager:
    """数据库管理器"""
    
    def __init__(self):
        self.logger = get_logger(self.__class__.__name__)
    
    async def health_check(self) -> bool:
        """数据库健康检查"""
        try:
            with get_db_context() as db:
                db.execute(text("SELECT 1"))
                return True
        except Exception as e:
            self.logger.error("数据库健康检查失败", error=str(e))
            return False
    
    async def cleanup_old_data(self, days: int = 30):
        """清理旧数据"""
        try:
            from datetime import datetime, timedelta
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            with get_db_context() as db:
                # 清理旧的K线数据
                deleted_klines = db.query(KlineData).filter(
                    KlineData.date < cutoff_date.strftime('%Y-%m-%d %H:%M:%S')
                ).delete()
                
                # 清理旧的系统日志
                deleted_logs = db.query(SystemLog).filter(
                    SystemLog.timestamp < cutoff_date
                ).delete()
                
                self.logger.info(
                    "数据清理完成",
                    deleted_klines=deleted_klines,
                    deleted_logs=deleted_logs,
                    cutoff_date=cutoff_date.isoformat()
                )
                
        except Exception as e:
            self.logger.error("数据清理失败", error=str(e))
            raise
    
    async def vacuum_database(self):
        """数据库维护"""
        try:
            with engine.connect() as conn:
                if "sqlite" in settings.database_url:
                    conn.execute(text("VACUUM"))
                    conn.execute(text("ANALYZE"))
                else:
                    conn.execute(text("VACUUM ANALYZE"))
                conn.commit()
                
            self.logger.info("数据库维护完成")
            
        except Exception as e:
            self.logger.error("数据库维护失败", error=str(e))
            raise


# 全局数据库管理器实例
db_manager = DatabaseManager()