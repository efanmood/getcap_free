<template>
  <div class="symbol-analysis">
    <el-card class="analysis-card">
      <template #header>
        <div class="card-header">
          <h3>单币种分析</h3>
          <div class="header-controls">
            <el-select
              v-model="selectedSymbol"
              placeholder="选择币种"
              filterable
              style="width: 200px; margin-right: 10px;"
              @change="onSymbolChange"
            >
              <el-option
                v-for="symbol in symbols"
                :key="symbol"
                :label="symbol"
                :value="symbol"
              />
            </el-select>
            
            <el-button 
              type="primary" 
              :loading="loading"
              @click="analyzeSymbol"
            >
              分析
            </el-button>
            
            <el-switch
              v-model="showBoll"
              active-text="显示BOLL"
              inactive-text="隐藏BOLL"
              style="margin-left: 20px;"
            />
          </div>
        </div>
      </template>

      <!-- 图表容器 -->
      <div class="chart-container">
        <div ref="chartRef" class="chart"></div>
      </div>

      <!-- 分析信息 -->
      <div class="analysis-info" v-if="analysisData">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-statistic 
              title="当前价格" 
              :value="currentPrice" 
              suffix="USDT"
              :precision="4"
            />
          </el-col>
          <el-col :span="6">
            <el-statistic 
              title="24H涨跌幅" 
              :value="priceChange24h" 
              suffix="%"
              :precision="2"
              :value-style="{ color: priceChange24h >= 0 ? '#67C23A' : '#F56C6C' }"
            />
          </el-col>
          <el-col :span="6">
            <el-statistic 
              title="24H成交额" 
              :value="volume24h" 
              :formatter="formatVolume"
            />
          </el-col>
          <el-col :span="6">
            <el-statistic 
              title="数据条数" 
              :value="analysisData.total_records"
            />
          </el-col>
        </el-row>
      </div>

      <!-- 更新时间 -->
      <div class="update-time" v-if="analysisData">
        数据时间: {{ formatTime(analysisData.timestamp) }}
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, computed, nextTick } from 'vue'
import { storeToRefs } from 'pinia'
import Plotly from 'plotly.js-dist'
import { useMarketStore } from '@/stores/market'
import { wsService } from '@/services/websocket'
import type { SymbolAnalysis } from '@/types/api'
import dayjs from 'dayjs'

const marketStore = useMarketStore()
const { symbols, loading } = storeToRefs(marketStore)

const chartRef = ref<HTMLElement>()
const selectedSymbol = ref('BTCUSDT')
const showBoll = ref(true)
const analysisData = ref<SymbolAnalysis | null>(null)

// 计算属性
const currentPrice = computed(() => {
  if (!analysisData.value?.data.length) return 0
  return analysisData.value.data[analysisData.value.data.length - 1].close
})

const priceChange24h = computed(() => {
  if (!analysisData.value?.data.length || analysisData.value.data.length < 24) return 0
  const data = analysisData.value.data
  const current = data[data.length - 1].close
  const prev24h = data[data.length - 24].close
  return ((current - prev24h) / prev24h) * 100
})

const volume24h = computed(() => {
  if (!analysisData.value?.data.length || analysisData.value.data.length < 24) return 0
  return analysisData.value.data
    .slice(-24)
    .reduce((sum, item) => sum + item.amount, 0)
})

// 格式化函数
const formatVolume = (value: number) => {
  if (value >= 1e9) return `${(value / 1e9).toFixed(1)}B`
  if (value >= 1e6) return `${(value / 1e6).toFixed(1)}M`
  if (value >= 1e3) return `${(value / 1e3).toFixed(1)}K`
  return value.toString()
}

const formatTime = (timestamp: string) => {
  return dayjs(timestamp).format('YYYY-MM-DD HH:mm:ss')
}

// 分析币种
const analyzeSymbol = async () => {
  if (!selectedSymbol.value) return

  try {
    const data = await marketStore.fetchSymbolAnalysis(selectedSymbol.value)
    analysisData.value = data
    await createChart()
    
    // 订阅该币种的实时数据
    marketStore.subscribeToSymbolData(selectedSymbol.value)
  } catch (error) {
    console.error('分析失败:', error)
  }
}

// 币种变化处理
const onSymbolChange = (symbol: string) => {
  if (analysisData.value?.symbol) {
    // 取消订阅之前的币种
    marketStore.unsubscribeFromSymbolData(analysisData.value.symbol)
  }
  selectedSymbol.value = symbol
}

// 创建图表
const createChart = async () => {
  if (!chartRef.value || !analysisData.value?.data.length) return

  await nextTick()

  const data = analysisData.value.data
  const dates = data.map(d => d.date)

  // 准备图表数据
  const traces: any[] = []

  // K线图
  traces.push({
    x: dates,
    open: data.map(d => d.open),
    high: data.map(d => d.high),
    low: data.map(d => d.low),
    close: data.map(d => d.close),
    type: 'candlestick',
    name: '价格',
    xaxis: 'x',
    yaxis: 'y',
    hovertext: data.map(d => `涨幅: ${d.change_pct}%<br>振幅: ${d.amplitude}%`),
    hoverinfo: 'text+x+y'
  })

  // BOLL线
  if (showBoll.value) {
    // 中轨
    traces.push({
      x: dates,
      y: data.map(d => d.boll_mid),
      type: 'scatter',
      mode: 'lines',
      name: 'BOLL中轨',
      line: { color: 'orange', width: 1 },
      xaxis: 'x',
      yaxis: 'y'
    })

    // 上轨
    traces.push({
      x: dates,
      y: data.map(d => d.boll_up),
      type: 'scatter',
      mode: 'lines',
      name: 'BOLL上轨',
      line: { color: 'blue', width: 1, dash: 'dash' },
      xaxis: 'x',
      yaxis: 'y'
    })

    // 下轨
    traces.push({
      x: dates,
      y: data.map(d => d.boll_low),
      type: 'scatter',
      mode: 'lines',
      name: 'BOLL下轨',
      line: { color: 'blue', width: 1, dash: 'dash' },
      xaxis: 'x',
      yaxis: 'y'
    })

    // 布林带填充
    traces.push({
      x: dates,
      y: data.map(d => d.boll_up),
      fill: 'tonexty',
      fillcolor: 'rgba(173,216,230,0.2)',
      line: { color: 'rgba(0,0,0,0)' },
      showlegend: false,
      hoverinfo: 'none',
      xaxis: 'x',
      yaxis: 'y'
    })
  }

  // 成交额
  traces.push({
    x: dates,
    y: data.map(d => d.amount),
    type: 'scatter',
    mode: 'lines',
    name: '成交额',
    line: { color: 'orange' },
    xaxis: 'x2',
    yaxis: 'y2'
  })

  // 资金效能
  traces.push({
    x: dates,
    y: data.map(d => d.effect_delta),
    type: 'bar',
    name: '资金效能',
    marker: {
      color: data.map(d => (d.effect_delta ?? 0) >= 0 ? 'royalblue' : 'gray')
    },
    xaxis: 'x3',
    yaxis: 'y3'
  })

  // 资金净流入
  traces.push({
    x: dates,
    y: data.map(d => d.delta),
    type: 'bar',
    name: '资金净流入',
    marker: {
      color: data.map(d => d.delta >= 0 ? 'green' : 'red')
    },
    xaxis: 'x4',
    yaxis: 'y4'
  })

  // 累计资金净流入
  traces.push({
    x: dates,
    y: data.map(d => d.delta_cumsum),
    type: 'scatter',
    mode: 'lines',
    name: '累计资金净流入',
    line: { color: 'blue' },
    xaxis: 'x4',
    yaxis: 'y4'
  })

  const layout = {
    title: `${selectedSymbol.value} 分析图表`,
    height: 1000,
    showlegend: true,
    legend: {
      orientation: 'h',
      y: 1.02,
      x: 1,
      xanchor: 'right'
    },
    grid: {
      rows: 4,
      columns: 1,
      subplots: [['xy'], ['x2y2'], ['x3y3'], ['x4y4']],
      roworder: 'top to bottom'
    },
    xaxis: {
      type: 'date',
      showticklabels: false,
      rangeslider: { visible: false }
    },
    xaxis2: {
      type: 'date',
      showticklabels: false,
      matches: 'x'  // 跨面板 X 轴联动：缩放/平移时四面板保持时间对齐
    },
    xaxis3: {
      type: 'date',
      showticklabels: false,
      matches: 'x'
    },
    xaxis4: {
      type: 'date',
      matches: 'x',
      rangeselector: {
        buttons: [
          { count: 3, label: '3D', step: 'day', stepmode: 'backward' },
          { count: 7, label: '7D', step: 'day', stepmode: 'backward' },
          { count: 14, label: '14D', step: 'day', stepmode: 'backward' },
          { step: 'all', label: '全部' }
        ]
      }
    },
    yaxis: {
      title: '价格 (USDT)',
      domain: [0.6, 1]
    },
    yaxis2: {
      title: '成交额',
      domain: [0.4, 0.55]
    },
    yaxis3: {
      title: '资金效能',
      domain: [0.2, 0.35]
    },
    yaxis4: {
      title: '资金净流入',
      domain: [0, 0.15]
    },
    template: 'plotly_white'
  }

  const config = {
    responsive: true,
    displayModeBar: true,
    modeBarButtonsToAdd: ['drawline', 'drawrect', 'eraseshape'],
    dragmode: 'pan'
  }

  await Plotly.newPlot(chartRef.value, traces, layout, config)
}

// 监听BOLL开关变化
watch(showBoll, () => {
  if (analysisData.value) {
    createChart()
  }
})

// 监听WebSocket数据更新
watch(() => wsService.symbolData, (symbolDataMap) => {
  const data = symbolDataMap.get(selectedSymbol.value)
  if (data) {
    analysisData.value = data
    createChart()
  }
}, { deep: true })

onMounted(async () => {
  // 获取币种列表
  await marketStore.fetchSymbols()
  
  // 设置默认币种
  if (symbols.value.length && symbols.value.includes('BTCUSDT')) {
    selectedSymbol.value = 'BTCUSDT'
  } else if (symbols.value.length) {
    selectedSymbol.value = symbols.value[0]
  }
})

onUnmounted(() => {
  if (chartRef.value) {
    Plotly.purge(chartRef.value)
  }
  
  // 取消订阅
  if (analysisData.value?.symbol) {
    marketStore.unsubscribeFromSymbolData(analysisData.value.symbol)
  }
})
</script>

<style scoped lang="scss">
.symbol-analysis {
  .analysis-card {
    margin-bottom: 20px;
  }

  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;

    h3 {
      margin: 0;
      color: #303133;
    }

    .header-controls {
      display: flex;
      align-items: center;
    }
  }

  .chart-container {
    .chart {
      width: 100%;
      min-height: 1000px;
    }
  }

  .analysis-info {
    margin-top: 20px;
    padding: 20px;
    background: #f8f9fa;
    border-radius: 8px;
  }

  .update-time {
    text-align: right;
    color: #909399;
    font-size: 12px;
    margin-top: 10px;
  }
}
</style>