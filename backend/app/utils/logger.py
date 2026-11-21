"""
结构化日志配置
"""
import os
import sys
import structlog
from pathlib import Path
from typing import Any, Dict
from rich.console import Console
from rich.logging import RichHandler
import logging
from logging.handlers import RotatingFileHandler

from ..config import settings


def setup_logging() -> None:
    """设置结构化日志"""
    
    # 创建日志目录
    log_dir = Path(settings.log_file).parent
    log_dir.mkdir(exist_ok=True)
    
    # 配置标准库日志
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper()),
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(console=Console(stderr=True), rich_tracebacks=True),
            RotatingFileHandler(
                settings.log_file,
                maxBytes=10*1024*1024,  # 10MB
                backupCount=5,
                encoding='utf-8'
            )
        ]
    )
    
    # 配置structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="ISO"),
            structlog.dev.ConsoleRenderer() if settings.debug else structlog.processors.JSONRenderer()
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper())
        ),
        logger_factory=structlog.WriteLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = None) -> structlog.BoundLogger:
    """获取结构化日志记录器"""
    return structlog.get_logger(name)


class LoggerMixin:
    """日志混入类"""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger = get_logger(self.__class__.__name__)
    
    def log_info(self, message: str, **kwargs):
        """记录信息日志"""
        self.logger.info(message, **kwargs)
    
    def log_error(self, message: str, **kwargs):
        """记录错误日志"""
        self.logger.error(message, **kwargs)
    
    def log_warning(self, message: str, **kwargs):
        """记录警告日志"""
        self.logger.warning(message, **kwargs)
    
    def log_debug(self, message: str, **kwargs):
        """记录调试日志"""
        self.logger.debug(message, **kwargs)


class RequestLogger:
    """请求日志中间件"""
    
    def __init__(self):
        self.logger = get_logger("request")
    
    async def log_request(self, request, response, process_time: float):
        """记录请求日志"""
        self.logger.info(
            "Request processed",
            method=request.method,
            url=str(request.url),
            status_code=response.status_code,
            process_time=f"{process_time:.4f}s",
            client_ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent", "")
        )


class ErrorLogger:
    """错误日志处理器"""
    
    def __init__(self):
        self.logger = get_logger("error")
    
    def log_exception(self, exc: Exception, context: Dict[str, Any] = None):
        """记录异常日志"""
        self.logger.error(
            "Exception occurred",
            exception_type=type(exc).__name__,
            exception_message=str(exc),
            context=context or {},
            exc_info=True
        )
    
    def log_api_error(self, endpoint: str, error: str, status_code: int = 500):
        """记录API错误"""
        self.logger.error(
            "API error",
            endpoint=endpoint,
            error=error,
            status_code=status_code
        )


# 全局日志实例
request_logger = RequestLogger()
error_logger = ErrorLogger()