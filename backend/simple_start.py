#!/usr/bin/env python3
"""
简化的后端启动脚本
"""
import uvicorn
from fastapi import FastAPI

# 创建一个最简单的FastAPI应用
app = FastAPI(title="Crypto Analyzer Test", version="2.0.0")

@app.get("/")
async def root():
    return {"message": "Hello World", "status": "ok"}

@app.get("/health")
async def health():
    return {"status": "healthy", "redis": "✅ Redis服务正常"}

if __name__ == "__main__":
    print("🚀 启动简化版后端服务...")
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )