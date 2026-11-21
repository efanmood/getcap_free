/**
 * API类型定义
 */

// 基础响应类型
export interface ApiResponse<T = any> {
  data?: T
  message?: string
  timestamp?: string
  status?: string
}

// 币种信息
export interface Symbol {
  symbol: string
  price_precision: number
  quantity_precision: number
  supply: number
  status?: string
}

// K线数据
export interface KlineData {
  timestamp: number
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number
  buy_amount: number
  sell_amount: number
  delta: number
  delta_cumsum?: number
  change_pct?: number
  amplitude?: number
  boll_mid?: number
  boll_up?: number
  boll_low?: number
  price_change?: number
  rolling_delta?: number
  effect_delta?: number
}

// 市场指标
export interface MarketMetric {
  symbol: string
  yinli: number
  delta_4h: number
  effect_delta: number
  buy_effect: number
  price_change: number
  current_price: number
  volume_24h: number
}

// 市场概览数据
export interface MarketOverview {
  metrics: MarketMetric[]
  timestamp: string
  total_symbols: number
}

// 单币种分析数据
export interface SymbolAnalysis {
  symbol: string
  data: KlineData[]
  timestamp: string
  total_records: number
}

// 健康检查响应
export interface HealthCheck {
  status: string
  timestamp: string
  services: {
    data_service: {
      status: string
      symbols_count?: number
      klines_count?: number
      latest_data_time?: string
    }
    binance_service: {
      status: string
    }
    database: {
      status: string
    }
  }
  websocket: {
    active_connections: number
    total_subscriptions: number
    clients: string[]
  }
}

// WebSocket消息类型
export enum WSMessageType {
  MARKET_DATA = 'market_data',
  SYMBOL_DATA = 'symbol_data',
  HEARTBEAT = 'heartbeat',
  ERROR = 'error',
  SUBSCRIBE = 'subscribe',
  UNSUBSCRIBE = 'unsubscribe',
  STATUS = 'status'
}

// WebSocket消息
export interface WSMessage<T = any> {
  type: WSMessageType
  data: T
}

// WebSocket订阅消息
export interface WSSubscribeMessage {
  channels: string[]
}

// WebSocket状态消息
export interface WSStatusMessage {
  status: string
  client_id?: string
  channels?: string[]
  timestamp: string
}

// WebSocket错误消息
export interface WSErrorMessage {
  error: string
  timestamp: string
}

// 系统统计
export interface SystemStats {
  data_service: {
    status: string
    symbols_count: number
    klines_count: number
    latest_data_time?: string
  }
  websocket: {
    active_connections: number
    total_subscriptions: number
    clients: string[]
  }
  timestamp: string
}