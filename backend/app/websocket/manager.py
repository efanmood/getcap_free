"""
WebSocket连接管理器
"""
import json
import asyncio
from typing import Dict, List, Set, Optional, Any
from datetime import datetime
from fastapi import WebSocket, WebSocketDisconnect
from enum import Enum

from ..utils.logger import get_logger, LoggerMixin
from ..services.data_service import data_service
from ..config import settings


class MessageType(str, Enum):
    """消息类型枚举"""
    MARKET_DATA = "market_data"
    SYMBOL_DATA = "symbol_data"
    HEARTBEAT = "heartbeat"
    ERROR = "error"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"
    STATUS = "status"


class WebSocketManager(LoggerMixin):
    """WebSocket连接管理器"""
    
    def __init__(self):
        super().__init__()
        # 存储活跃连接
        self.active_connections: Dict[str, WebSocket] = {}
        # 存储订阅信息
        self.subscriptions: Dict[str, Set[str]] = {}
        # 心跳任务
        self.heartbeat_task: Optional[asyncio.Task] = None
        # 数据推送任务
        self.data_push_task: Optional[asyncio.Task] = None
        
    async def connect(self, websocket: WebSocket, client_id: str):
        """接受WebSocket连接"""
        try:
            await websocket.accept()
            self.active_connections[client_id] = websocket
            self.subscriptions[client_id] = set()
            
            self.log_info(f"WebSocket连接建立", client_id=client_id)
            
            # 发送连接成功消息
            await self.send_message(client_id, {
                "type": MessageType.STATUS,
                "data": {
                    "status": "connected",
                    "client_id": client_id,
                    "timestamp": datetime.utcnow().isoformat()
                }
            })
            
            # 启动后台任务
            if not self.heartbeat_task or self.heartbeat_task.done():
                self.heartbeat_task = asyncio.create_task(self._heartbeat_loop())
            
            if not self.data_push_task or self.data_push_task.done():
                self.data_push_task = asyncio.create_task(self._data_push_loop())
                
        except Exception as e:
            self.log_error(f"WebSocket连接失败", client_id=client_id, error=str(e))
            raise
    
    def disconnect(self, client_id: str):
        """断开WebSocket连接"""
        try:
            if client_id in self.active_connections:
                del self.active_connections[client_id]
            
            if client_id in self.subscriptions:
                del self.subscriptions[client_id]
            
            self.log_info(f"WebSocket连接断开", client_id=client_id)
            
            # 如果没有活跃连接，停止后台任务
            if not self.active_connections:
                if self.heartbeat_task and not self.heartbeat_task.done():
                    self.heartbeat_task.cancel()
                
                if self.data_push_task and not self.data_push_task.done():
                    self.data_push_task.cancel()
                    
        except Exception as e:
            self.log_error(f"断开WebSocket连接失败", client_id=client_id, error=str(e))
    
    async def send_message(self, client_id: str, message: Dict[str, Any]):
        """发送消息给指定客户端"""
        try:
            if client_id in self.active_connections:
                websocket = self.active_connections[client_id]
                await websocket.send_text(json.dumps(message, ensure_ascii=False))
                
        except WebSocketDisconnect:
            self.log_warning(f"客户端连接已断开", client_id=client_id)
            self.disconnect(client_id)
        except Exception as e:
            self.log_error(f"发送消息失败", client_id=client_id, error=str(e))
    
    async def broadcast(self, message: Dict[str, Any], message_type: str = None):
        """广播消息给所有客户端"""
        if not self.active_connections:
            return
        
        # 过滤订阅了该消息类型的客户端
        target_clients = []
        if message_type:
            for client_id, subscriptions in self.subscriptions.items():
                if message_type in subscriptions:
                    target_clients.append(client_id)
        else:
            target_clients = list(self.active_connections.keys())
        
        # 并发发送消息
        tasks = [
            self.send_message(client_id, message) 
            for client_id in target_clients
        ]
        
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
            self.log_debug(f"广播消息完成", 
                          message_type=message_type, 
                          clients_count=len(target_clients))
    
    async def handle_message(self, client_id: str, message: str):
        """处理客户端消息"""
        try:
            data = json.loads(message)
            message_type = data.get("type")
            payload = data.get("data", {})
            
            if message_type == MessageType.SUBSCRIBE:
                await self._handle_subscribe(client_id, payload)
            elif message_type == MessageType.UNSUBSCRIBE:
                await self._handle_unsubscribe(client_id, payload)
            elif message_type == MessageType.HEARTBEAT:
                await self._handle_heartbeat(client_id)
            else:
                self.log_warning(f"未知消息类型", 
                               client_id=client_id, 
                               message_type=message_type)
                
        except json.JSONDecodeError:
            self.log_error(f"消息格式错误", client_id=client_id, message=message)
            await self.send_error(client_id, "Invalid JSON format")
        except Exception as e:
            self.log_error(f"处理消息失败", client_id=client_id, error=str(e))
            await self.send_error(client_id, str(e))
    
    async def _handle_subscribe(self, client_id: str, payload: Dict[str, Any]):
        """处理订阅请求"""
        try:
            channels = payload.get("channels", [])
            if not isinstance(channels, list):
                channels = [channels]
            
            for channel in channels:
                self.subscriptions[client_id].add(channel)
            
            self.log_info(f"订阅成功", client_id=client_id, channels=channels)
            
            await self.send_message(client_id, {
                "type": MessageType.STATUS,
                "data": {
                    "status": "subscribed",
                    "channels": list(self.subscriptions[client_id]),
                    "timestamp": datetime.utcnow().isoformat()
                }
            })
            
        except Exception as e:
            self.log_error(f"处理订阅失败", client_id=client_id, error=str(e))
            await self.send_error(client_id, f"Subscribe failed: {str(e)}")
    
    async def _handle_unsubscribe(self, client_id: str, payload: Dict[str, Any]):
        """处理取消订阅请求"""
        try:
            channels = payload.get("channels", [])
            if not isinstance(channels, list):
                channels = [channels]
            
            for channel in channels:
                self.subscriptions[client_id].discard(channel)
            
            self.log_info(f"取消订阅成功", client_id=client_id, channels=channels)
            
            await self.send_message(client_id, {
                "type": MessageType.STATUS,
                "data": {
                    "status": "unsubscribed",
                    "channels": list(self.subscriptions[client_id]),
                    "timestamp": datetime.utcnow().isoformat()
                }
            })
            
        except Exception as e:
            self.log_error(f"处理取消订阅失败", client_id=client_id, error=str(e))
            await self.send_error(client_id, f"Unsubscribe failed: {str(e)}")
    
    async def _handle_heartbeat(self, client_id: str):
        """处理心跳消息"""
        await self.send_message(client_id, {
            "type": MessageType.HEARTBEAT,
            "data": {
                "timestamp": datetime.utcnow().isoformat()
            }
        })
    
    async def send_error(self, client_id: str, error_message: str):
        """发送错误消息"""
        await self.send_message(client_id, {
            "type": MessageType.ERROR,
            "data": {
                "error": error_message,
                "timestamp": datetime.utcnow().isoformat()
            }
        })
    
    async def _heartbeat_loop(self):
        """心跳循环"""
        try:
            while self.active_connections:
                await asyncio.sleep(settings.websocket_heartbeat)
                
                # 发送心跳给所有连接
                heartbeat_message = {
                    "type": MessageType.HEARTBEAT,
                    "data": {
                        "timestamp": datetime.utcnow().isoformat(),
                        "active_connections": len(self.active_connections)
                    }
                }
                
                await self.broadcast(heartbeat_message)
                
        except asyncio.CancelledError:
            self.log_info("心跳任务已取消")
        except Exception as e:
            self.log_error("心跳任务异常", error=str(e))
    
    async def _data_push_loop(self):
        """数据推送循环"""
        try:
            while self.active_connections:
                await asyncio.sleep(60)  # 每分钟推送一次
                
                # 推送市场数据
                if any(MessageType.MARKET_DATA in subs for subs in self.subscriptions.values()):
                    market_data = await data_service.calculate_market_metrics()
                    if market_data:
                        await self.broadcast({
                            "type": MessageType.MARKET_DATA,
                            "data": market_data
                        }, MessageType.MARKET_DATA)
                
        except asyncio.CancelledError:
            self.log_info("数据推送任务已取消")
        except Exception as e:
            self.log_error("数据推送任务异常", error=str(e))
    
    async def push_symbol_data(self, symbol: str):
        """推送单币种数据"""
        try:
            # 检查是否有客户端订阅了该币种
            interested_clients = []
            for client_id, subscriptions in self.subscriptions.items():
                if f"symbol:{symbol}" in subscriptions:
                    interested_clients.append(client_id)
            
            if not interested_clients:
                return
            
            # 获取数据
            symbol_data = await data_service.get_symbol_analysis(symbol)
            if symbol_data:
                message = {
                    "type": MessageType.SYMBOL_DATA,
                    "data": symbol_data
                }
                
                # 发送给感兴趣的客户端
                tasks = [
                    self.send_message(client_id, message) 
                    for client_id in interested_clients
                ]
                await asyncio.gather(*tasks, return_exceptions=True)
                
        except Exception as e:
            self.log_error(f"推送 {symbol} 数据失败", error=str(e))
    
    def get_stats(self) -> Dict[str, Any]:
        """获取连接统计信息"""
        return {
            "active_connections": len(self.active_connections),
            "total_subscriptions": sum(len(subs) for subs in self.subscriptions.values()),
            "clients": list(self.active_connections.keys()),
            "timestamp": datetime.utcnow().isoformat()
        }


# 全局WebSocket管理器实例
websocket_manager = WebSocketManager()