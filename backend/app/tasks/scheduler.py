"""
定时任务调度器
"""
import asyncio
from typing import Optional
from datetime import datetime, time
import schedule

from ..config import settings
from ..utils.logger import get_logger, LoggerMixin
from ..services.data_service import data_service
from ..database import db_manager
from ..websocket.manager import websocket_manager, MessageType


class TaskScheduler(LoggerMixin):
    """任务调度器"""
    
    def __init__(self):
        super().__init__()
        self.running = False
        self.scheduler_task: Optional[asyncio.Task] = None
    
    async def start(self):
        """启动调度器"""
        if self.running:
            self.log_warning("调度器已在运行")
            return
        
        self.running = True
        self.log_info("启动任务调度器...")
        
        # 配置定时任务
        self._setup_jobs()
        
        # 启动调度循环
        self.scheduler_task = asyncio.create_task(self._scheduler_loop())
        
        self.log_info("任务调度器启动完成")
    
    async def stop(self):
        """停止调度器"""
        if not self.running:
            return
        
        self.running = False
        self.log_info("停止任务调度器...")
        
        # 取消调度任务
        if self.scheduler_task and not self.scheduler_task.done():
            self.scheduler_task.cancel()
            try:
                await self.scheduler_task
            except asyncio.CancelledError:
                pass
        
        # 清除所有任务
        schedule.clear()
        
        self.log_info("任务调度器已停止")
    
    def _setup_jobs(self):
        """设置定时任务"""
        # 数据更新任务 - 每5分钟
        schedule.every(settings.data_update_interval // 60).minutes.do(
            self._schedule_async_job, self._update_data_job
        )
        
        # 数据库维护任务 - 每天凌晨2点
        schedule.every().day.at("02:00").do(
            self._schedule_async_job, self._maintenance_job
        )
        
        # 缓存清理任务 - 每小时
        schedule.every().hour.do(
            self._schedule_async_job, self._cache_cleanup_job
        )
        
        # 健康检查任务 - 每10分钟
        schedule.every(10).minutes.do(
            self._schedule_async_job, self._health_check_job
        )
        
        self.log_info("定时任务配置完成", 
                     data_update_interval=f"{settings.data_update_interval // 60}分钟")
    
    def _schedule_async_job(self, coro_func):
        """调度异步任务"""
        if self.running:
            asyncio.create_task(coro_func())
    
    async def _scheduler_loop(self):
        """调度器主循环"""
        try:
            while self.running:
                schedule.run_pending()
                await asyncio.sleep(1)
                
        except asyncio.CancelledError:
            self.log_info("调度器循环已取消")
        except Exception as e:
            self.log_error("调度器循环异常", error=str(e))
    
    async def _update_data_job(self):
        """数据更新任务"""
        try:
            self.log_info("开始执行数据更新任务...")
            
            # 更新币种信息
            symbols_result = await data_service.update_symbols_data()
            
            # 更新K线数据
            klines_result = await data_service.update_kline_data()
            
            if symbols_result or klines_result:
                # 推送更新通知
                await websocket_manager.broadcast({
                    "type": MessageType.MARKET_DATA,
                    "data": await data_service.calculate_market_metrics()
                }, MessageType.MARKET_DATA)
                
                self.log_info("数据更新任务完成", 
                             symbols_updated=symbols_result,
                             klines_updated=klines_result)
            else:
                self.log_warning("数据更新任务未成功执行")
                
        except Exception as e:
            self.log_error("数据更新任务失败", error=str(e))
    
    async def _maintenance_job(self):
        """数据库维护任务"""
        try:
            self.log_info("开始执行数据库维护任务...")
            
            # 清理旧数据
            await db_manager.cleanup_old_data(days=30)
            
            # 数据库优化
            await db_manager.vacuum_database()
            
            self.log_info("数据库维护任务完成")
            
        except Exception as e:
            self.log_error("数据库维护任务失败", error=str(e))
    
    async def _cache_cleanup_job(self):
        """缓存清理任务"""
        try:
            self.log_info("开始执行缓存清理任务...")
            
            from ..services.cache_service import cache_service
            
            # 清理过期的缓存键
            patterns_to_clean = [
                "temp_*",  # 临时缓存
                "old_*",   # 旧数据缓存
            ]
            
            total_cleaned = 0
            for pattern in patterns_to_clean:
                cleaned = await cache_service.clear_pattern(pattern)
                total_cleaned += cleaned
            
            self.log_info("缓存清理任务完成", cleaned_keys=total_cleaned)
            
        except Exception as e:
            self.log_error("缓存清理任务失败", error=str(e))
    
    async def _health_check_job(self):
        """健康检查任务"""
        try:
            self.log_debug("执行健康检查...")
            
            # 检查数据服务
            data_health = await data_service.health_check()
            
            # 检查数据库
            db_health = await db_manager.health_check()
            
            # 记录健康状态
            if data_health.get("status") != "healthy" or not db_health:
                self.log_warning("系统健康检查发现问题", 
                               data_service=data_health.get("status"),
                               database=db_health)
            else:
                self.log_debug("系统健康检查正常")
                
        except Exception as e:
            self.log_error("健康检查任务失败", error=str(e))
    
    async def run_job_now(self, job_name: str):
        """立即执行指定任务"""
        job_map = {
            "update_data": self._update_data_job,
            "maintenance": self._maintenance_job,
            "cache_cleanup": self._cache_cleanup_job,
            "health_check": self._health_check_job
        }
        
        if job_name not in job_map:
            raise ValueError(f"未知任务: {job_name}")
        
        self.log_info(f"手动执行任务: {job_name}")
        await job_map[job_name]()
    
    def get_job_status(self) -> dict:
        """获取任务状态"""
        jobs = []
        for job in schedule.jobs:
            jobs.append({
                "job": str(job.job_func),
                "next_run": job.next_run.isoformat() if job.next_run else None,
                "interval": str(job.interval),
                "unit": job.unit
            })
        
        return {
            "running": self.running,
            "jobs_count": len(schedule.jobs),
            "jobs": jobs,
            "timestamp": datetime.utcnow().isoformat()
        }


# 全局调度器实例
task_scheduler = TaskScheduler()


async def start_scheduler():
    """启动调度器"""
    await task_scheduler.start()


async def stop_scheduler():
    """停止调度器"""
    await task_scheduler.stop()


async def run_job_now(job_name: str):
    """立即执行任务"""
    await task_scheduler.run_job_now(job_name)


def get_scheduler_status():
    """获取调度器状态"""
    return task_scheduler.get_job_status()