/**
 * 市场数据状态管理
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { MarketOverview, MarketMetric, SymbolAnalysis } from '@/types/api'
import { apiService } from '@/services/api'
import { wsService } from '@/services/websocket'

export const useMarketStore = defineStore('market', () => {
  // 状态
  const marketData = ref<MarketOverview | null>(null)
  const symbolsData = ref<Map<string, SymbolAnalysis>>(new Map())
  const symbols = ref<string[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const lastUpdateTime = ref<string>('')

  // 计算属性
  const sortedMetrics = computed(() => {
    if (!marketData.value?.metrics) return []
    return [...marketData.value.metrics].sort((a, b) => a.delta_4h - b.delta_4h)
  })

  const topGainers = computed(() => {
    if (!marketData.value?.metrics) return []
    return [...marketData.value.metrics]
      .sort((a, b) => b.price_change - a.price_change)
      .slice(0, 10)
  })

  const topLosers = computed(() => {
    if (!marketData.value?.metrics) return []
    return [...marketData.value.metrics]
      .sort((a, b) => a.price_change - b.price_change)
      .slice(0, 10)
  })

  const topVolume = computed(() => {
    if (!marketData.value?.metrics) return []
    return [...marketData.value.metrics]
      .sort((a, b) => b.volume_24h - a.volume_24h)
      .slice(0, 10)
  })

  // 方法
  // fetchSymbols 不切换全局 loading——SymbolAnalysis.onMounted 会调用它，
  // 而 App.vue 用 loading 门控整个内容区，两者叠加会导致组件反复卸载/重挂（请求风暴）
  const fetchSymbols = async () => {
    try {
      error.value = null
      symbols.value = await apiService.getSymbols()
    } catch (err) {
      error.value = err instanceof Error ? err.message : '获取币种列表失败'
      console.error('获取币种列表失败:', err)
    }
  }

  const fetchMarketOverview = async () => {
    try {
      // 仅在首次（尚无数据）时显示全屏 loading，避免后续刷新卸载已挂载的图表组件
      if (!marketData.value) loading.value = true
      error.value = null
      const data = await apiService.getMarketOverview()
      marketData.value = data
      lastUpdateTime.value = data.timestamp
    } catch (err) {
      error.value = err instanceof Error ? err.message : '获取市场数据失败'
      console.error('获取市场数据失败:', err)
    } finally {
      loading.value = false
    }
  }

  const fetchSymbolAnalysis = async (symbol: string, limit: number = 200) => {
    try {
      const data = await apiService.getSymbolAnalysis(symbol, limit)
      symbolsData.value.set(symbol, data)
      return data
    } catch (err) {
      error.value = err instanceof Error ? err.message : `获取${symbol}分析数据失败`
      console.error(`获取${symbol}分析数据失败:`, err)
      throw err
    }
  }

  const getSymbolData = (symbol: string): SymbolAnalysis | null => {
    return symbolsData.value.get(symbol) || null
  }

  const subscribeToMarketData = () => {
    wsService.subscribe('market_data')
  }

  const subscribeToSymbolData = (symbol: string) => {
    wsService.subscribe(`symbol:${symbol}`)
  }

  const unsubscribeFromSymbolData = (symbol: string) => {
    wsService.unsubscribe(`symbol:${symbol}`)
  }

  const updateMarketDataFromWS = (data: MarketOverview) => {
    marketData.value = data
    lastUpdateTime.value = data.timestamp
  }

  const updateSymbolDataFromWS = (data: SymbolAnalysis) => {
    symbolsData.value.set(data.symbol, data)
  }

  const clearError = () => {
    error.value = null
  }

  const refreshData = async () => {
    await Promise.all([
      fetchSymbols(),
      fetchMarketOverview()
    ])
  }

  const triggerDataUpdate = async (options: {
    symbols?: string[]
    updateSymbols?: boolean
    updateKlines?: boolean
  } = {}) => {
    try {
      loading.value = true
      await apiService.triggerDataUpdate(options)
      // 触发更新后，等待一段时间再刷新数据
      setTimeout(() => {
        refreshData()
      }, 2000)
    } catch (err) {
      error.value = err instanceof Error ? err.message : '触发数据更新失败'
      console.error('触发数据更新失败:', err)
    } finally {
      loading.value = false
    }
  }

  // 搜索和过滤
  const searchSymbols = (query: string): string[] => {
    if (!query) return symbols.value
    const lowerQuery = query.toLowerCase()
    return symbols.value.filter(symbol => 
      symbol.toLowerCase().includes(lowerQuery)
    )
  }

  const filterMetricsByChange = (minChange?: number, maxChange?: number): MarketMetric[] => {
    if (!marketData.value?.metrics) return []
    
    return marketData.value.metrics.filter(metric => {
      if (minChange !== undefined && metric.price_change < minChange) return false
      if (maxChange !== undefined && metric.price_change > maxChange) return false
      return true
    })
  }

  const filterMetricsByVolume = (minVolume?: number): MarketMetric[] => {
    if (!marketData.value?.metrics) return []
    
    return marketData.value.metrics.filter(metric => {
      if (minVolume !== undefined && metric.volume_24h < minVolume) return false
      return true
    })
  }

  // 统计信息
  const getMarketStats = computed(() => {
    if (!marketData.value?.metrics) {
      return {
        totalSymbols: 0,
        gainers: 0,
        losers: 0,
        unchanged: 0,
        avgPriceChange: 0,
        totalVolume: 0
      }
    }

    const metrics = marketData.value.metrics
    const gainers = metrics.filter(m => m.price_change > 0).length
    const losers = metrics.filter(m => m.price_change < 0).length
    const unchanged = metrics.filter(m => m.price_change === 0).length
    const avgPriceChange = metrics.reduce((sum, m) => sum + m.price_change, 0) / metrics.length
    const totalVolume = metrics.reduce((sum, m) => sum + m.volume_24h, 0)

    return {
      totalSymbols: metrics.length,
      gainers,
      losers,
      unchanged,
      avgPriceChange: Number(avgPriceChange.toFixed(2)),
      totalVolume: Number(totalVolume.toFixed(0))
    }
  })

  return {
    // 状态
    marketData,
    symbolsData,
    symbols,
    loading,
    error,
    lastUpdateTime,
    
    // 计算属性
    sortedMetrics,
    topGainers,
    topLosers,
    topVolume,
    getMarketStats,
    
    // 方法
    fetchSymbols,
    fetchMarketOverview,
    fetchSymbolAnalysis,
    getSymbolData,
    subscribeToMarketData,
    subscribeToSymbolData,
    unsubscribeFromSymbolData,
    updateMarketDataFromWS,
    updateSymbolDataFromWS,
    clearError,
    refreshData,
    triggerDataUpdate,
    searchSymbols,
    filterMetricsByChange,
    filterMetricsByVolume
  }
})

export default useMarketStore