/**
 * API服务
 */
import axios, { AxiosInstance, AxiosResponse } from 'axios'
import { ElMessage } from 'element-plus'
import type {
  MarketOverview,
  SymbolAnalysis,
  HealthCheck,
  SystemStats
} from '@/types/api'

class ApiService {
  private instance: AxiosInstance

  constructor() {
    this.instance = axios.create({
      baseURL: '/api/v1',
      timeout: 30000,
      headers: {
        'Content-Type': 'application/json'
      }
    })

    this.setupInterceptors()
  }

  private setupInterceptors() {
    // 请求拦截器
    this.instance.interceptors.request.use(
      (config) => {
        // 可以在这里添加认证token等
        return config
      },
      (error) => {
        return Promise.reject(error)
      }
    )

    // 响应拦截器
    this.instance.interceptors.response.use(
      (response: AxiosResponse) => {
        return response
      },
      (error) => {
        const message = error.response?.data?.message || error.message || '请求失败'
        ElMessage.error(message)
        return Promise.reject(error)
      }
    )
  }

  // 健康检查
  async healthCheck(): Promise<HealthCheck> {
    const response = await this.instance.get<HealthCheck>('/health')
    return response.data
  }

  // 获取币种列表（后端直接返回 {symbols: [...], count, timestamp}）
  async getSymbols(): Promise<string[]> {
    const response = await this.instance.get<{ symbols: string[] }>('/symbols')
    return response.data.symbols || []
  }

  // 获取市场概览
  async getMarketOverview(): Promise<MarketOverview> {
    const response = await this.instance.get<MarketOverview>('/market/overview')
    return response.data
  }

  // 获取单币种分析
  async getSymbolAnalysis(symbol: string, limit: number = 200): Promise<SymbolAnalysis> {
    const response = await this.instance.get<SymbolAnalysis>(`/symbol/${symbol}/analysis`, {
      params: { limit }
    })
    return response.data
  }

  // 手动触发数据更新
  async triggerDataUpdate(options: {
    symbols?: string[]
    updateSymbols?: boolean
    updateKlines?: boolean
  } = {}): Promise<any> {
    const response = await this.instance.post('/data/update', null, {
      params: options
    })
    return response.data
  }

  // 获取缓存统计
  async getCacheStats(): Promise<any> {
    const response = await this.instance.get('/cache/stats')
    return response.data
  }

  // 清除缓存
  async clearCache(pattern?: string): Promise<any> {
    const response = await this.instance.delete('/cache', {
      params: pattern ? { pattern } : {}
    })
    return response.data
  }

  // 获取系统统计
  async getSystemStats(): Promise<SystemStats> {
    const response = await this.instance.get<SystemStats>('/stats')
    return response.data
  }

  // 运行维护任务
  async runMaintenance(): Promise<any> {
    const response = await this.instance.post('/admin/maintenance')
    return response.data
  }

  // 获取日志
  async getLogs(limit: number = 100, level?: string): Promise<any> {
    const response = await this.instance.get('/admin/logs', {
      params: { limit, level }
    })
    return response.data
  }
}

export const apiService = new ApiService()
export default apiService