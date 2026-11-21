<template>
  <div class="market-overview">
    <el-card class="overview-card">
      <template #header>
        <div class="card-header">
          <h3>市场概览</h3>
          <div class="header-actions">
            <el-button 
              type="primary" 
              size="small" 
              :loading="loading"
              @click="refreshData"
            >
              刷新数据
            </el-button>
            <el-button 
              type="success" 
              size="small"
              @click="subscribeToUpdates"
              :disabled="wsConnected"
            >
              {{ wsConnected ? '已订阅实时更新' : '订阅实时更新' }}
            </el-button>
          </div>
        </div>
      </template>

      <!-- 统计信息 -->
      <div class="stats-row" v-if="marketStats">
        <el-row :gutter="20">
          <el-col :span="4">
            <el-statistic title="总币种数" :value="marketStats.totalSymbols" />
          </el-col>
          <el-col :span="4">
            <el-statistic title="上涨" :value="marketStats.gainers" value-style="color: #67C23A" />
          </el-col>
          <el-col :span="4">
            <el-statistic title="下跌" :value="marketStats.losers" value-style="color: #F56C6C" />
          </el-col>
          <el-col :span="4">
            <el-statistic title="平盘" :value="marketStats.unchanged" />
          </el-col>
          <el-col :span="4">
            <el-statistic 
              title="平均涨幅" 
              :value="marketStats.avgPriceChange" 
              suffix="%" 
              :precision="2"
              :value-style="{ color: marketStats.avgPriceChange >= 0 ? '#67C23A' : '#F56C6C' }"
            />
          </el-col>
          <el-col :span="4">
            <el-statistic 
              title="总成交额" 
              :value="marketStats.totalVolume" 
              :formatter="formatVolume"
            />
          </el-col>
        </el-row>
      </div>

      <!-- 图表容器 -->
      <div class="chart-container">
        <div ref="chartRef" class="chart"></div>
      </div>

      <!-- 更新时间 -->
      <div class="update-time" v-if="lastUpdateTime">
        最后更新: {{ formatTime(lastUpdateTime) }}
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { storeToRefs } from 'pinia'
import Plotly from 'plotly.js-dist'
import { useMarketStore } from '@/stores/market'
import { wsService } from '@/services/websocket'
import dayjs from 'dayjs'

const marketStore = useMarketStore()
const { 
  sortedMetrics, 
  loading, 
  lastUpdateTime,
  getMarketStats: marketStats 
} = storeToRefs(marketStore)

const chartRef = ref<HTMLElement>()
const wsConnected = ref(false)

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

// 创建图表
const createChart = async () => {
  if (!chartRef.value || !sortedMetrics.value.length) return

  await nextTick()

  const metrics = sortedMetrics.value
  const symbols = metrics.map(m => m.symbol)

  // 创建子图
  const fig = {
    data: [
      // 引力指标
      {
        x: symbols,
        y: metrics.map(m => m.yinli),
        type: 'scatter',
        mode: 'lines',
        name: '引力指标',
        line: { color: 'blue' },
        xaxis: 'x',
        yaxis: 'y'
      },
      // 4H资金净流入
      {
        x: symbols,
        y: metrics.map(m => m.delta_4h),
        type: 'bar',
        name: '4H资金净流入',
        marker: { color: 'green' },
        xaxis: 'x',
        yaxis: 'y2'
      },
      // 资金效能
      {
        x: symbols,
        y: metrics.map(m => m.effect_delta),
        type: 'bar',
        name: '资金效能',
        marker: { color: 'red' },
        xaxis: 'x',
        yaxis: 'y3'
      },
      // 价格变动
      {
        x: symbols,
        y: metrics.map(m => m.price_change),
        type: 'scatter',
        mode: 'lines',
        name: '价格变动(%)',
        line: { color: 'purple' },
        xaxis: 'x',
        yaxis: 'y4'
      }
    ],
    layout: {
      title: '4H资金流向图表',
      height: 800,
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
        subplots: [['xy'], ['xy2'], ['xy3'], ['xy4']],
        roworder: 'top to bottom'
      },
      xaxis: {
        title: '币种',
        showticklabels: false
      },
      xaxis2: {
        title: '币种',
        showticklabels: false
      },
      xaxis3: {
        title: '币种',
        showticklabels: false
      },
      xaxis4: {
        title: '币种'
      },
      yaxis: {
        title: '引力指标',
        domain: [0.775, 1]
      },
      yaxis2: {
        title: '4H资金净流入',
        domain: [0.525, 0.725]
      },
      yaxis3: {
        title: '资金效能',
        domain: [0.275, 0.475]
      },
      yaxis4: {
        title: '价格变动(%)',
        domain: [0, 0.225]
      },
      template: 'plotly_white'
    },
    config: {
      responsive: true,
      displayModeBar: true,
      modeBarButtonsToAdd: ['drawline', 'drawrect', 'eraseshape'],
      dragmode: 'pan'
    }
  }

  await Plotly.newPlot(chartRef.value, fig.data, fig.layout, fig.config)
}

// 更新图表
const updateChart = async () => {
  if (!chartRef.value || !sortedMetrics.value.length) return

  const metrics = sortedMetrics.value
  const symbols = metrics.map(m => m.symbol)

  const update = {
    x: [symbols, symbols, symbols, symbols],
    y: [
      metrics.map(m => m.yinli),
      metrics.map(m => m.delta_4h),
      metrics.map(m => m.effect_delta),
      metrics.map(m => m.price_change)
    ]
  }

  await Plotly.restyle(chartRef.value, update, [0, 1, 2, 3])
}

// 刷新数据
const refreshData = async () => {
  await marketStore.fetchMarketOverview()
}

// 订阅实时更新
const subscribeToUpdates = () => {
  marketStore.subscribeToMarketData()
  wsConnected.value = true
}

// 监听WebSocket数据更新
watch(() => wsService.marketData.value, (newData) => {
  if (newData) {
    marketStore.updateMarketDataFromWS(newData)
    updateChart()
  }
})

// 监听数据变化
watch(sortedMetrics, () => {
  if (chartRef.value && sortedMetrics.value.length) {
    updateChart()
  }
}, { deep: true })

onMounted(async () => {
  // 获取初始数据
  await refreshData()
  
  // 创建图表
  await createChart()
  
  // 检查WebSocket连接状态
  wsConnected.value = wsService.connected.value
})

onUnmounted(() => {
  if (chartRef.value) {
    Plotly.purge(chartRef.value)
  }
})
</script>

<style scoped lang="scss">
.market-overview {
  .overview-card {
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

    .header-actions {
      display: flex;
      gap: 10px;
    }
  }

  .stats-row {
    margin-bottom: 20px;
    padding: 20px;
    background: #f8f9fa;
    border-radius: 8px;
  }

  .chart-container {
    .chart {
      width: 100%;
      min-height: 800px;
    }
  }

  .update-time {
    text-align: right;
    color: #909399;
    font-size: 12px;
    margin-top: 10px;
  }
}
</style>