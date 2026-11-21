/**
 * WebSocket服务
 */
import { ref, reactive } from 'vue'
import { ElMessage } from 'element-plus'
import type { 
  WSMessage, 
  WSMessageType, 
  WSSubscribeMessage,
  WSStatusMessage,
  WSErrorMessage,
  MarketOverview,
  SymbolAnalysis
} from '@/types/api'

export class WebSocketService {
  private ws: WebSocket | null = null
  private reconnectTimer: number | null = null
  private heartbeatTimer: number | null = null
  private reconnectAttempts = 0
  private maxReconnectAttempts = 5
  private reconnectInterval = 5000

  // 响应式状态
  public connected = ref(false)
  public connecting = ref(false)
  public clientId = ref<string>('')
  public subscriptions = ref<string[]>([])
  
  // 数据状态
  public marketData = ref<MarketOverview | null>(null)
  public symbolData = reactive<Map<string, SymbolAnalysis>>(new Map())

  constructor() {
    this.connect()
  }

  private getWebSocketUrl(): string {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.host
    return `${protocol}//${host}/api/v1/ws`
  }

  public connect(): void {
    if (this.ws?.readyState === WebSocket.CONNECTING) {
      return
    }

    this.connecting.value = true
    
    try {
      this.ws = new WebSocket(this.getWebSocketUrl())
      this.setupEventHandlers()
    } catch (error) {
      console.error('WebSocket连接失败:', error)
      this.connecting.value = false
      this.scheduleReconnect()
    }
  }

  private setupEventHandlers(): void {
    if (!this.ws) return

    this.ws.onopen = () => {
      console.log('WebSocket连接已建立')
      this.connected.value = true
      this.connecting.value = false
      this.reconnectAttempts = 0
      this.startHeartbeat()
    }

    this.ws.onmessage = (event) => {
      try {
        const message: WSMessage = JSON.parse(event.data)
        this.handleMessage(message)
      } catch (error) {
        console.error('解析WebSocket消息失败:', error)
      }
    }

    this.ws.onclose = (event) => {
      console.log('WebSocket连接已关闭:', event.code, event.reason)
      this.connected.value = false
      this.connecting.value = false
      this.stopHeartbeat()
      
      if (!event.wasClean) {
        this.scheduleReconnect()
      }
    }

    this.ws.onerror = (error) => {
      console.error('WebSocket错误:', error)
      this.connecting.value = false
    }
  }

  private handleMessage(message: WSMessage): void {
    switch (message.type) {
      case 'status':
        this.handleStatusMessage(message.data as WSStatusMessage)
        break
      
      case 'market_data':
        this.handleMarketData(message.data as MarketOverview)
        break
      
      case 'symbol_data':
        this.handleSymbolData(message.data as SymbolAnalysis)
        break
      
      case 'heartbeat':
        // 心跳消息，无需处理
        break
      
      case 'error':
        this.handleErrorMessage(message.data as WSErrorMessage)
        break
      
      default:
        console.warn('未知的WebSocket消息类型:', message.type)
    }
  }

  private handleStatusMessage(data: WSStatusMessage): void {
    if (data.client_id) {
      this.clientId.value = data.client_id
    }
    
    if (data.channels) {
      this.subscriptions.value = data.channels
    }

    console.log('WebSocket状态更新:', data.status)
  }

  private handleMarketData(data: MarketOverview): void {
    this.marketData.value = data
    console.log('收到市场数据更新:', data.total_symbols, '个币种')
  }

  private handleSymbolData(data: SymbolAnalysis): void {
    this.symbolData.set(data.symbol, data)
    console.log('收到币种数据更新:', data.symbol)
  }

  private handleErrorMessage(data: WSErrorMessage): void {
    console.error('WebSocket错误消息:', data.error)
    ElMessage.error(`WebSocket错误: ${data.error}`)
  }

  private startHeartbeat(): void {
    this.heartbeatTimer = window.setInterval(() => {
      this.sendMessage({
        type: 'heartbeat' as WSMessageType,
        data: {}
      })
    }, 30000) // 30秒心跳
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectAttempts >= this.maxReconnectAttempts) {
      console.error('WebSocket重连次数已达上限')
      ElMessage.error('WebSocket连接失败，请刷新页面重试')
      return
    }

    this.reconnectTimer = window.setTimeout(() => {
      console.log(`WebSocket重连尝试 ${this.reconnectAttempts + 1}/${this.maxReconnectAttempts}`)
      this.reconnectAttempts++
      this.connect()
    }, this.reconnectInterval)
  }

  public sendMessage(message: WSMessage): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(message))
    } else {
      console.warn('WebSocket未连接，无法发送消息')
    }
  }

  public subscribe(channels: string | string[]): void {
    const channelArray = Array.isArray(channels) ? channels : [channels]
    
    this.sendMessage({
      type: 'subscribe' as WSMessageType,
      data: { channels: channelArray } as WSSubscribeMessage
    })
  }

  public unsubscribe(channels: string | string[]): void {
    const channelArray = Array.isArray(channels) ? channels : [channels]
    
    this.sendMessage({
      type: 'unsubscribe' as WSMessageType,
      data: { channels: channelArray } as WSSubscribeMessage
    })
  }

  public disconnect(): void {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    
    this.stopHeartbeat()
    
    if (this.ws) {
      this.ws.close(1000, '主动断开连接')
      this.ws = null
    }
    
    this.connected.value = false
    this.connecting.value = false
  }

  public getConnectionStatus(): {
    connected: boolean
    connecting: boolean
    clientId: string
    subscriptions: string[]
  } {
    return {
      connected: this.connected.value,
      connecting: this.connecting.value,
      clientId: this.clientId.value,
      subscriptions: this.subscriptions.value
    }
  }
}

// 全局WebSocket服务实例
export const wsService = new WebSocketService()
export default wsService