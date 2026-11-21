"""
API路由定义
"""
from fastapi import APIRouter, HTTPException, Depends, Query, WebSocket, WebSocketDisconnect
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime

from ..services.data_service import data_service
from ..services.binance_service import binance_service
from ..services.cache_service import cache_service
from ..websocket.manager import websocket_manager, MessageType
from ..utils.logger import get_logger
from ..database import db_manager

logger = get_logger(__name__)

# 创建路由器
api_router = APIRouter(prefix="/api/v1")


@api_router.get("/health")
async def health_check():
    """健康检查接口"""
    try:
        # 检查各个服务的健康状态
        data_health = await data_service.health_check()
        binance_health = await binance_service.health_check()
        db_health = await db_manager.health_check()
        
        overall_status = "healthy" if all([
            data_health.get("status") == "healthy",
            binance_health,
            db_health
        ]) else "unhealthy"
        
        return {
            "status": overall_status,
            "timestamp": datetime.utcnow().isoformat(),
            "services": {
                "data_service": data_health,
                "binance_service": {"status": "healthy" if binance_health else "unhealthy"},
                "database": {"status": "healthy" if db_health else "unhealthy"}
            },
            "websocket": websocket_manager.get_stats()
        }
        
    except Exception as e:
        logger.error("健康检查失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/symbols")
async def get_symbols():
    """获取币种列表"""
    try:
        symbols = await data_service.get_symbols_list()
        return {
            "symbols": symbols,
            "count": len(symbols),
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error("获取币种列表失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/market/overview")
async def get_market_overview():
    """获取市场概览数据"""
    try:
        metrics = await data_service.calculate_market_metrics()
        if not metrics:
            raise HTTPException(status_code=404, detail="No market data available")
        
        return metrics
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("获取市场概览失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/symbol/{symbol}/analysis")
async def get_symbol_analysis(
    symbol: str,
    limit: int = Query(default=200, ge=1, le=1000, description="数据条数限制")
):
    """获取单币种分析数据"""
    try:
        analysis = await data_service.get_symbol_analysis(symbol, limit)
        if not analysis:
            raise HTTPException(status_code=404, detail=f"No data found for symbol {symbol}")
        
        return analysis
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取 {symbol} 分析数据失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.post("/data/update")
async def trigger_data_update(
    symbols: Optional[List[str]] = None,
    update_symbols: bool = Query(default=True, description="是否更新币种信息"),
    update_klines: bool = Query(default=True, description="是否更新K线数据")
):
    """手动触发数据更新"""
    try:
        results = {}
        
        if update_symbols:
            symbol_result = await data_service.update_symbols_data()
            results["symbols_updated"] = symbol_result
        
        if update_klines:
            kline_result = await data_service.update_kline_data(symbols)
            results["klines_updated"] = kline_result
        
        # 清除相关缓存
        await cache_service.clear_pattern("market_*")
        await cache_service.clear_pattern("symbol_*")
        
        return {
            "status": "completed",
            "results": results,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error("手动数据更新失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/cache/stats")
async def get_cache_stats():
    """获取缓存统计信息"""
    try:
        # 这里可以添加Redis统计信息的获取
        return {
            "status": "active" if cache_service.redis_client else "inactive",
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error("获取缓存统计失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.delete("/cache")
async def clear_cache(
    pattern: Optional[str] = Query(default=None, description="缓存键模式，如 'market_*'")
):
    """清除缓存"""
    try:
        if pattern:
            cleared = await cache_service.clear_pattern(pattern)
        else:
            # 清除所有应用相关缓存
            patterns = ["market_*", "symbol_*", "metrics_*", "symbols:*"]
            cleared = 0
            for p in patterns:
                cleared += await cache_service.clear_pattern(p)
        
        return {
            "status": "completed",
            "cleared_keys": cleared,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error("清除缓存失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/stats")
async def get_system_stats():
    """获取系统统计信息"""
    try:
        data_health = await data_service.health_check()
        websocket_stats = websocket_manager.get_stats()
        
        return {
            "data_service": data_health,
            "websocket": websocket_stats,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error("获取系统统计失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# WebSocket路由
@api_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket连接端点"""
    client_id = str(uuid.uuid4())
    
    try:
        await websocket_manager.connect(websocket, client_id)
        
        while True:
            # 接收客户端消息
            message = await websocket.receive_text()
            await websocket_manager.handle_message(client_id, message)
            
    except WebSocketDisconnect:
        logger.info(f"WebSocket客户端断开连接", client_id=client_id)
    except Exception as e:
        logger.error(f"WebSocket连接异常", client_id=client_id, error=str(e))
    finally:
        websocket_manager.disconnect(client_id)


# 管理接口
@api_router.post("/admin/maintenance")
async def run_maintenance():
    """运行数据库维护"""
    try:
        await db_manager.vacuum_database()
        await db_manager.cleanup_old_data(days=30)
        
        return {
            "status": "completed",
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error("数据库维护失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/admin/logs")
async def get_recent_logs(
    limit: int = Query(default=100, ge=1, le=1000),
    level: Optional[str] = Query(default=None, description="日志级别过滤")
):
    """获取最近的日志记录"""
    try:
        # 这里可以实现从数据库或日志文件读取日志
        # 暂时返回空数据
        return {
            "logs": [],
            "total": 0,
            "timestamp": datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        logger.error("获取日志失败", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))