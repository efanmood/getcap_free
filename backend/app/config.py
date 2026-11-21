"""
配置管理模块
"""
import os
from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """应用配置"""
    
    # 应用基础配置
    app_name: str = "Crypto Analyzer"
    app_version: str = "2.0.0"
    debug: bool = Field(default=False, env="DEBUG")
    
    # 服务器配置
    host: str = Field(default="0.0.0.0", env="HOST")
    port: int = Field(default=8000, env="PORT")
    
    # 数据库配置
    database_url: str = Field(default="sqlite:///./crypto_analyzer.db", env="DATABASE_URL")
    
    # Redis配置（单应用部署模式不配置，缓存自动降级为进程内实现）
    redis_url: Optional[str] = Field(default=None, env="REDIS_URL")
    
    # Binance API配置
    binance_api_key: Optional[str] = Field(default=None, env="BINANCE_API_KEY")
    binance_api_secret: Optional[str] = Field(default=None, env="BINANCE_API_SECRET")
    
    # 代理配置（服务器部署不需要）
    # proxy_url: Optional[str] = Field(default=None, env="PROXY_URL")
    
    # 数据更新配置
    data_update_interval: int = Field(default=300, env="DATA_UPDATE_INTERVAL")  # 5分钟
    websocket_heartbeat: int = Field(default=30, env="WEBSOCKET_HEARTBEAT")  # 30秒
    
    # 缓存配置
    cache_ttl: int = Field(default=60, env="CACHE_TTL")  # 1分钟
    
    # 日志配置
    log_level: str = Field(default="INFO", env="LOG_LEVEL")
    log_file: str = Field(default="logs/app.log", env="LOG_FILE")
    
    # CORS配置
    cors_origins: list[str] = Field(
        default=["http://localhost:3000", "http://localhost:5173"],
        env="CORS_ORIGINS"
    )
    
    # JWT配置
    secret_key: str = Field(default="your-secret-key-change-in-production", env="SECRET_KEY")
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # CoinGecko 供应量兜底（可选 Demo Key，留空走免费公开限额）
    coingecko_api_key: Optional[str] = Field(default=None, env="CG_API_KEY")
    
    class Config:
        env_file = ".env"
        case_sensitive = False


# 全局配置实例
settings = Settings()


class DatabaseConfig:
    """数据库配置"""
    
    @staticmethod
    def get_database_url() -> str:
        """获取数据库连接URL

        平台注入的 DATABASE_URL 使用 postgresql:// 前缀（默认指向 psycopg2 方言）。
        容器内已预装 psycopg3，此处归一化为 postgresql+psycopg:// 方言，
        与 SQLAlchemy 2.0 原生兼容；显式声明方言的 URL 不受影响。
        """
        url = settings.database_url
        if url.startswith("postgresql://") and "+psycopg" not in url:
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url
    
    @staticmethod
    def get_engine_kwargs() -> dict:
        """获取数据库引擎参数"""
        if "sqlite" in settings.database_url:
            return {
                "pool_pre_ping": True,
                "pool_recycle": 300,
                "connect_args": {
                    "check_same_thread": False,
                    "timeout": 20
                }
            }
        else:
            return {
                "pool_pre_ping": True,
                "pool_recycle": 300,
                "pool_size": 10,
                "max_overflow": 20
            }


class ProxyConfig:
    """代理配置（服务器部署不需要代理）"""
    
    @staticmethod
    def get_proxy_dict() -> Optional[dict]:
        """获取代理配置字典（服务器上返回None）"""
        return None
    
    @staticmethod
    def get_aiohttp_connector_kwargs() -> dict:
        """获取aiohttp连接器参数（服务器上返回空字典）"""
        return {}