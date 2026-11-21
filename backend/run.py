"""
应用启动脚本
"""
import os
import sys
import uvicorn
from pathlib import Path

# 添加项目根目录到Python路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from app.config import settings
from app.utils.logger import setup_logging, get_logger

# 设置环境变量
os.environ.setdefault("PYTHONPATH", str(project_root))

def main():
    """主函数"""
    # 设置日志
    setup_logging()
    logger = get_logger(__name__)
    
    logger.info(f"启动 {settings.app_name} v{settings.app_version}")
    logger.info(f"运行模式: {'开发' if settings.debug else '生产'}")
    logger.info(f"监听地址: {settings.host}:{settings.port}")
    
    # 启动服务器
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
        access_log=True,
        reload_dirs=[str(project_root / "app")] if settings.debug else None
    )

if __name__ == "__main__":
    main()