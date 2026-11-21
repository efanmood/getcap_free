"""
FastAPI应用主入口（单应用部署模式：API + WebSocket + 前端静态托管）
"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import time
import uvicorn

from .config import settings
from .utils.logger import setup_logging, get_logger, request_logger, error_logger
from .database import init_database, init_redis, close_redis
from .services.cache_service import cache_service
from .services.data_service import data_service
from .api.routes import api_router
from .tasks.scheduler import start_scheduler, stop_scheduler


# 设置日志
setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    logger.info("应用启动中...")
    
    try:
        # 初始化数据库
        init_database()
        logger.info("数据库初始化完成")
        
        # 初始化Redis
        await init_redis()
        await cache_service.init_redis()
        logger.info("缓存服务初始化完成")
        
        # 启动定时任务
        await start_scheduler()
        logger.info("定时任务启动完成")
        
        # 初始数据更新
        logger.info("执行初始数据更新...")
        await data_service.update_symbols_data()
        await data_service.update_kline_data()
        logger.info("初始数据更新完成")
        
        logger.info("应用启动完成")
        
        yield
        
    except Exception as e:
        logger.error("应用启动失败", error=str(e))
        raise
    finally:
        # 清理资源
        logger.info("应用关闭中...")
        
        try:
            await stop_scheduler()
            await cache_service.close()
            await close_redis()
            logger.info("应用关闭完成")
        except Exception as e:
            logger.error("应用关闭时出错", error=str(e))


# 创建FastAPI应用
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="加密货币量化分析系统 API",
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None
)

# 添加中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def logging_middleware(request: Request, call_next):
    """请求日志中间件"""
    start_time = time.time()
    
    try:
        response = await call_next(request)
        process_time = time.time() - start_time
        
        # 记录请求日志
        await request_logger.log_request(request, response, process_time)
        
        # 添加响应头
        response.headers["X-Process-Time"] = str(process_time)
        return response
        
    except Exception as e:
        process_time = time.time() - start_time
        error_logger.log_exception(e, {
            "method": request.method,
            "url": str(request.url),
            "process_time": process_time
        })
        raise


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常处理器"""
    error_logger.log_exception(exc, {
        "method": request.method,
        "url": str(request.url),
        "client_ip": request.client.host if request.client else None
    })
    
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": str(exc) if settings.debug else "An error occurred",
            "timestamp": time.time()
        }
    )


# 注册路由
app.include_router(api_router)


# ---- 前端静态资源托管（单应用部署模式） ----
# 前端构建产物位于 app/static/（由项目根目录的 build_frontend.sh 生成）。
# 未构建前端时（纯后端开发模式）自动跳过托管，仅提供 API。

STATIC_DIR = Path(__file__).parent / "static"


@app.get("/ping")
async def ping():
    """简单的健康检查"""
    return {"status": "ok", "timestamp": time.time()}


if (STATIC_DIR / "index.html").is_file():
    # vite 构建的带 hash 资源目录（js/css/图片等）
    if (STATIC_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        """SPA回退：API路由已优先注册，其余路径返回静态文件或前端页面"""
        # 未匹配到的 API 路径返回404，避免回退到 index.html 掩盖错误
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        file = STATIC_DIR / full_path
        if file.is_file():
            return FileResponse(file)
        return FileResponse(STATIC_DIR / "index.html")

    logger.info("前端静态资源托管已启用", static_dir=str(STATIC_DIR))
else:
    @app.get("/", include_in_schema=False)
    async def root():
        """根路径（未构建前端时返回服务信息）"""
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "status": "running",
            "timestamp": time.time(),
            "docs_url": "/docs" if settings.debug else None
        }


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
        access_log=True
    )