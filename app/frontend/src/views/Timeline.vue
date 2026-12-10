<script setup>
import { ref, computed, onMounted } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, MarkLineComponent } from 'echarts/components'
import { api } from '../api.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'

use([CanvasRenderer, BarChart, GridComponent, TooltipComponent, MarkLineComponent])
const props = defineProps({ id: String })
const data = ref(null)
const year = ref(null)
const reps = ref(null)
const prevReps = ref(null)
const ai = ref(null)
const aiState = ref('idle') // idle | loading | unavailable | error
const error = ref('')

const years = computed(() => data.value?.years ?? [])
const countOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  grid: { left: 50, right: 20, top: 20, bottom: 30 },
  xAxis: { type: 'category', data: years.value.map((y) => y.year + (y.incomplete ? '*' : '')) },
  yAxis: { type: 'value' },
  series: [{ type: 'bar', data: years.value.map((y) => ({
    value: y.count,
    itemStyle: { color: y.incomplete ? '#c9d3e0' : '#2f5d9e', decal: y.incomplete ? { symbol: 'rect', dashArrayX: [1, 0], dashArrayY: [2, 3], rotation: Math.PI / 4 } : undefined },
  })) }],
}))
const shiftOption = computed(() => ({
  tooltip: { trigger: 'axis', formatter: (ps) => {
    const y = years.value[ps[0].dataIndex]
    if (!y.shift) return `${y.year}：無前一年可比較`
    const s = y.shift
    return `${y.year} vs ${s.prev_year}<br/>強度比 ${s.ratio.toFixed(2)}x<br/>觀測 ${s.obs.toFixed(3)} / 虛無 ${s.null.toFixed(3)}<br/>p = ${s.p}`
  } },
  grid: { left: 50, right: 20, top: 20, bottom: 30 },
  xAxis: { type: 'category', data: years.value.map((y) => y.year) },
  yAxis: { type: 'value', name: '倍數' },
  series: [{ type: 'bar', data: years.value.map((y) => y.shift?.ratio ?? null),
    itemStyle: { color: '#b7791f' },
    markLine: { silent: true, symbol: 'none', data: [{ yAxis: 1, name: '1x' }], lineStyle: { type: 'dashed', color: '#555' }, label: { formatter: '1x（無變化）' } } }],
}))

async function pick(y) {
  year.value = y
  reps.value = null; ai.value = null; aiState.value = 'idle'
  reps.value = await api.representatives(props.id, y)
  const prev = years.value.find((v) => v.year === y - 1)
  prevReps.value = prev ? await api.representatives(props.id, y - 1) : null
}
async function explain() {
  aiState.value = 'loading'
  try {
    ai.value = await api.shift(props.id, year.value, (prevReps.value?.results ?? []).map((p) => p.row), reps.value.results.map((p) => p.row))
    aiState.value = 'done'
  } catch (e) { aiState.value = e.status === 503 ? 'unavailable' : 'error' }
}
function onClick(p) { pick(years.value[p.dataIndex].year) }
onMounted(async () => {
  try { data.value = await api.timeline(props.id) } catch (e) { error.value = '載入時間軸失敗' }
})
</script>
<template>
  <h1>{{ id }} 時間軸</h1>
  <div class="mute">{{ error }}</div>
  <template v-if="data">
    <div class="card">
      <h3>每年論文數</h3>
      <v-chart class="chart" :option="countOption" autoresize />
      <div class="mute">* 2022 年資料不完整（標示斜線），計數偏低。</div>
    </div>
    <div class="card">
      <h3>相對前一年的轉變強度</h3>
      <v-chart class="chart" :option="shiftOption" autoresize @click="onClick" />
      <div class="mute">虛線為 1x 參考線；滑過長條可看 p 值。點長條或下方年份查看代表論文。</div>
      <div class="row" style="margin-top:8px">
        <button v-for="y in years" :key="y.year" :class="{ ghost: year !== y.year }" :data-testid="`year-${y.year}`" @click="pick(y.year)">
          {{ y.year }}<span v-if="y.incomplete">*</span>
        </button>
      </div>
    </div>
    <div v-if="reps" class="card" data-testid="reps">
      <h3>{{ year }} 年代表論文</h3>
      <div class="mute">重要性資料涵蓋率 {{ Math.round(reps.importance_coverage * 100) }}%（未涵蓋者顯示「無資料」，不代表不重要）</div>
      <div v-for="p in reps.results" :key="p.row" class="card">
        <router-link :to="`/vertical/${p.row}`"><b>{{ p.title }}</b></router-link>
        <div class="mute">{{ p.authors }} · {{ p.v1 }} · {{ p.arxiv_id }}</div>
        <span class="badge">相似度 {{ p.similarity.toFixed(2) }}</span>
        <ImportanceBadge :importance="p.importance" />
      </div>
      <QueryInspector :query="reps.query" />
    </div>
    <div v-if="reps" class="card ai" data-testid="ai-panel">
      <h3>此轉變的 AI 說明 <span class="badge warn">AI 生成，請核對原文</span></h3>
      <button v-if="aiState === 'idle'" @click="explain" data-testid="ai-go">產生說明</button>
      <div v-if="aiState === 'loading'" class="mute">產生中…</div>
      <div v-if="aiState === 'unavailable'" class="mute">AI 服務目前不可用。</div>
      <div v-if="aiState === 'error'" class="mute">產生失敗。</div>
      <div v-if="ai" data-testid="ai-summary">{{ ai.summary }}
        <div class="mute">引用：<span v-for="r in ai.cited_rows" :key="r">{{ [...reps.results, ...(prevReps?.results ?? [])].find((p) => p.row === r)?.title ?? r }}；</span></div>
        <div class="mute">模型 {{ ai.model }} · {{ ai.source }}</div>
      </div>
    </div>
  </template>
</template>
