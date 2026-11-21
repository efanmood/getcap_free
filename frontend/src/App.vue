<template>
  <div id="app">
    <el-container class="app-container">
      <!-- 头部 -->
      <el-header class="app-header">
        <div class="header-content">
          <h1 class="app-title">加密货币量化分析系统 v2.0</h1>
          <div class="header-actions">
            <!-- WebSocket连接状态 -->
            <el-tag 
              :type="wsStatus.connected ? 'success' : 'danger'"
              size="small"
              class="ws-status"
            >
              {{ wsStatus.connected ? '已连接' : '未连接' }}
            </el-tag>
            
            <!-- 系统状态 -->
            <el-dropdown @command="handleSystemAction">
              <el-button type="text" size="small">
                系统管理 <el-icon><arrow-down /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="refresh">刷新数据</el-dropdown-item>
                  <el-dropdown-item command="update">触发更新</el-dropdown-item>
                  <el-dropdown-item command="clear-cache">清除缓存</el-dropdown-item>
                  <el-dropdown-item command="health">健康检查</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </div>
      </el-header>

      <!-- 主体内容 -->
      <el-main class="app-main">
        <!-- 错误提示 -->
        <el-alert
          v-if="error"
          :title="error"
          type="error"
          show-icon
          closable
          @close="clearError"
          class="error-alert"
        />

        <!-- 主要内容：内容区保持常驻挂载，loading 用 v-loading 遮罩呈现。
             禁止用 v-if 门控本区域——onMounted 里发起请求的组件一旦被 loading
             卸载，重挂后会再次请求，形成 mount→fetch→loading→unmount 死循环 -->
        <div v-loading="loading" element-loading-text="加载中...">
          <!-- 市场概览 -->
          <MarketOverview />

          <!-- 单币种分析 -->
          <SymbolAnalysis />
        </div>
      </el-main>

      <!-- 底部 -->
      <el-footer class="app-footer">
        <div class="footer-content">
          <span>© 2024 加密货币量化分析系统</span>
          <span>最后更新: {{ lastUpdateTime }}</span>
        </div>
      </el-footer>
    </el-container>

    <!-- 系统状态对话框 -->
    <el-dialog
      v-model="showHealthDialog"
      title="系统健康状态"
      width="600px"
    >
      <div v-if="healthData">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="整体状态">
            <el-tag :type="healthData.status === 'healthy' ? 'success' : 'danger'">
              {{ healthData.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="数据服务">
            <el-tag :type="healthData.services.data_service.status === 'healthy' ? 'success' : 'danger'">
              {{ healthData.services.data_service.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="币种数量">
            {{ healthData.services.data_service.symbols_count || 0 }}
          </el-descriptions-item>
          <el-descriptions-item label="K线数据量">
            {{ healthData.services.data_service.klines_count || 0 }}
          </el-descriptions-item>
          <el-descriptions-item label="WebSocket连接">
            {{ healthData.websocket.active_connections }}
          </el-descriptions-item>
          <el-descriptions-item label="订阅数">
            {{ healthData.websocket.total_subscriptions }}
          </el-descriptions-item>
        </el-descriptions>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { storeToRefs } from 'pinia'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import { useMarketStore } from '@/stores/market'
import { wsService } from '@/services/websocket'
import { apiService } from '@/services/api'
import MarketOverview from '@/components/MarketOverview.vue'
import SymbolAnalysis from '@/components/SymbolAnalysis.vue'
import type { HealthCheck } from '@/types/api'

const marketStore = useMarketStore()
const { loading, error, lastUpdateTime } = storeToRefs(marketStore)

const showHealthDialog = ref(false)
const healthData = ref<HealthCheck | null>(null)

// WebSocket状态
const wsStatus = computed(() => wsService.getConnectionStatus())

// 系统操作处理
const handleSystemAction = async (command: string) => {
  try {
    switch (command) {
      case 'refresh':
        await marketStore.refreshData()
        ElMessage.success('数据刷新完成')
        break
        
      case 'update':
        await ElMessageBox.confirm('确定要触发数据更新吗？', '确认操作', {
          type: 'warning'
        })
        await marketStore.triggerDataUpdate()
        ElMessage.success('数据更新已触发')
        break
        
      case 'clear-cache':
        await ElMessageBox.confirm('确定要清除所有缓存吗？', '确认操作', {
          type: 'warning'
        })
        await apiService.clearCache()
        ElMessage.success('缓存清除完成')
        break
        
      case 'health':
        healthData.value = await apiService.healthCheck()
        showHealthDialog.value = true
        break
    }
  } catch (error) {
    if (error !== 'cancel') {
      console.error('系统操作失败:', error)
    }
  }
}

// 清除错误
const clearError = () => {
  marketStore.clearError()
}

// 初始化应用
const initApp = async () => {
  try {
    // 获取初始数据
    await marketStore.refreshData()
    
    // 订阅市场数据更新
    marketStore.subscribeToMarketData()
    
    ElMessage.success('应用初始化完成')
  } catch (error) {
    console.error('应用初始化失败:', error)
    ElMessage.error('应用初始化失败，请刷新页面重试')
  }
}

onMounted(() => {
  initApp()
})

onUnmounted(() => {
  // 断开WebSocket连接
  wsService.disconnect()
})
</script>

<style lang="scss">
// 全局样式
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
  background-color: #f5f7fa;
}

#app {
  height: 100vh;
  
  .app-container {
    height: 100%;
    
    .app-header {
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      color: white;
      box-shadow: 0 2px 12px 0 rgba(0, 0, 0, 0.1);
      
      .header-content {
        display: flex;
        justify-content: space-between;
        align-items: center;
        height: 100%;
        
        .app-title {
          margin: 0;
          font-size: 24px;
          font-weight: 600;
        }
        
        .header-actions {
          display: flex;
          align-items: center;
          gap: 15px;
          
          .ws-status {
            font-size: 12px;
          }
          
          .el-button {
            color: white;
            
            &:hover {
              background-color: rgba(255, 255, 255, 0.1);
            }
          }
        }
      }
    }
    
    .app-main {
      padding: 20px;
      overflow-y: auto;
      
      .error-alert {
        margin-bottom: 20px;
      }
      
      .loading-container {
        display: flex;
        justify-content: center;
        align-items: center;
        height: 400px;
      }
    }
    
    .app-footer {
      background: #f8f9fa;
      border-top: 1px solid #e9ecef;
      
      .footer-content {
        display: flex;
        justify-content: space-between;
        align-items: center;
        height: 100%;
        color: #6c757d;
        font-size: 14px;
      }
    }
  }
}

// Element Plus 样式覆盖
.el-card {
  border-radius: 12px;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.08);
  
  .el-card__header {
    background: #fafbfc;
    border-bottom: 1px solid #e9ecef;
  }
}

.el-button {
  border-radius: 8px;
}

.el-select {
  .el-input__inner {
    border-radius: 8px;
  }
}

// 响应式设计
@media (max-width: 768px) {
  .app-header {
    .header-content {
      flex-direction: column;
      gap: 10px;
      
      .app-title {
        font-size: 20px;
      }
    }
  }
  
  .app-main {
    padding: 10px;
  }
}
</style>