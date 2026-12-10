<script setup>
import { ref, computed, onMounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, AxisPointerComponent, TitleComponent } from 'echarts/components'
import { api } from '../api.js'
import { isDark, cssVar } from '../lib/theme.js'
import { nameOf } from '../lib/categories.js'
import { num, compact, authorsShort, arxivUrl } from '../lib/format.js'
import { journey, remember } from '../lib/journey.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'
import CiteText from '../components/CiteText.vue'

use([CanvasRenderer, BarChart, GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, AxisPointerComponent, TitleComponent])
const props = defineProps({ id: String })
const route = useRoute()
const router = useRouter()

const data = ref(null)
const error = ref(false)
const year = ref(null)
const reps = ref(null)
const prevReps = ref(null)
const repsState = ref('idle') // idle | loading | error
const tab = ref('cur') // cur | prev
const ai = ref(null)
const aiState = ref('idle') // idle | loading | done | unavailable | error
const hot = ref(null)
const chart = ref(null)
const yearStrip = ref(null)

const allYears = computed(() => data.value?.years ?? [])
// 首頁的 AI 解讀可以帶年份範圍進來，只顯示那一段
const range = computed(() => {
  const f = Number(route.query.from), t = Number(route.query.to)
  return f && t && f <= t ? [f, t] : null
})
const years = computed(() => (range.value ? allYears.value.filter((y) => y.year >= range.value[0] && y.year <= range.value[1]) : allYears.value))
const total = computed(() => data.value?.entity?.count ?? allYears.value.reduce((s, y) => s + y.count, 0))
const ranked = computed(() => years.value.filter((y) => y.shift && !y.incomplete).sort((a, b) => b.shift.ratio - a.shift.ratio))
const top3 = computed(() => ranked.value.slice(0, 3))
const peak = computed(() => years.value.filter((y) => !y.incomplete).reduce((m, y) => (!m || y.count > m.count ? y : m), null))
const cur = computed(() => years.value.find((y) => y.year === year.value))
const fmtP = (p) => (p <= 0.001 ? 'p ≤ 0.001' : `p = ${p.toFixed(3)}`)
const strength = (r) => (r >= 3 ? '明顯轉向' : r >= 1.8 ? '有轉向' : r >= 1.2 ? '小幅變化' : '幾乎沒變')

const option = computed(() => {
  void isDark.value // 主題切換時重新讀顏色
  const c = { count: cssVar('--series-count'), shift: cssVar('--series-shift'), grid: cssVar('--grid'), axis: cssVar('--axis'), mute: cssVar('--mute'), ink: cssVar('--ink'), surface: cssVar('--surface'), band: cssVar('--accent-soft'), line: cssVar('--line') }
  const xs = years.value.map((y) => String(y.year))
  const topSet = new Set(top3.value.map((y) => y.year))
  const band = year.value ? [[{ xAxis: String(year.value) }, { xAxis: String(year.value) }]] : []
  const axisX = (i, show) => ({ type: 'category', gridIndex: i, data: xs, axisTick: { show: false }, axisLine: { lineStyle: { color: c.axis } }, axisLabel: { show, color: c.mute, fontSize: 11, formatter: (v) => (years.value.find((y) => String(y.year) === v)?.incomplete ? v + '*' : v) } })
  const axisY = (i, name, fmt) => ({ type: 'value', gridIndex: i, name, nameTextStyle: { color: c.mute, fontSize: 11, align: 'left', padding: [0, 0, 0, -38] }, splitNumber: 3, axisLabel: { color: c.mute, fontSize: 11, formatter: fmt }, splitLine: { lineStyle: { color: c.grid } } })
  const mark = { silent: true, itemStyle: { color: c.band, opacity: 0.9 }, data: band }
  return {
    animationDuration: 300,
    textStyle: { fontFamily: 'inherit' },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: c.line, opacity: 0.35 } },
      backgroundColor: c.surface, borderColor: c.line, textStyle: { color: c.ink, fontSize: 13 },
      formatter: (ps) => {
        const y = years.value[ps[0].dataIndex]
        const s = y.shift
        return `<b>${y.year} 年</b>${y.incomplete ? '（資料不完整）' : ''}<br/>論文數　<b>${num(y.count)}</b><br/>` +
          (s ? `轉向強度　<b>${s.ratio.toFixed(2)}×</b>（${strength(s.ratio)}）<br/><span style="opacity:.7">相對 ${s.prev_year} 年・${fmtP(s.p)}</span>` : '<span style="opacity:.7">沒有前一年可比較</span>')
      },
    },
    grid: [{ left: 52, right: 16, top: 30, height: 120 }, { left: 52, right: 16, top: 196, height: 130 }],
    xAxis: [axisX(0, false), axisX(1, true)],
    yAxis: [axisY(0, '論文數', (v) => compact(v)), axisY(1, '轉向強度（倍）', (v) => v + '×')],
    series: [
      { name: '論文數', type: 'bar', xAxisIndex: 0, yAxisIndex: 0, barMaxWidth: 22, markArea: mark,
        data: years.value.map((y) => ({ value: y.count, itemStyle: { color: c.count, opacity: y.incomplete ? 0.4 : 1, borderRadius: [4, 4, 0, 0], decal: y.incomplete ? { symbol: 'rect', dashArrayX: [1, 0], dashArrayY: [2, 3], rotation: -Math.PI / 4, color: c.surface } : undefined } })) },
      { name: '轉向強度', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 22, markArea: mark,
        label: { show: true, position: 'top', color: c.ink, fontSize: 11, fontWeight: 700, formatter: (p) => (topSet.has(years.value[p.dataIndex].year) ? p.value.toFixed(1) + '×' : '') },
        markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.axis }, label: { show: false }, data: [{ yAxis: 1 }] },
        data: years.value.map((y) => ({ value: y.shift?.ratio ?? null, itemStyle: { color: c.shift, opacity: y.incomplete ? 0.4 : 1, borderRadius: [4, 4, 0, 0] } })) },
    ],
  }
})

function onZrClick(e) {
  const inst = chart.value
  if (!inst) return
  for (const gi of [0, 1]) {
    if (inst.containPixel({ gridIndex: gi }, [e.offsetX, e.offsetY])) {
      const [xi] = inst.convertFromPixel({ gridIndex: gi }, [e.offsetX, e.offsetY])
      const y = years.value[Math.round(xi)]
      if (y) select(y.year)
      return
    }
  }
}
function select(y) {
  if (y === year.value) return
  router.replace({ query: { ...route.query, year: y } })
}
function step(d) {
  const i = years.value.findIndex((y) => y.year === year.value)
  const n = years.value[i + d]
  if (n) select(n.year)
}
async function loadYear(y) {
  year.value = y
  journey.category = props.id; journey.year = y
  reps.value = null; prevReps.value = null; ai.value = null; aiState.value = 'idle'; tab.value = 'cur'; repsState.value = 'loading'
  try {
    const hasPrev = allYears.value.some((v) => v.year === y - 1)
    const [a, b] = await Promise.all([api.representatives(props.id, y), hasPrev ? api.representatives(props.id, y - 1).catch(() => null) : null])
    if (year.value !== y) return
    reps.value = a; prevReps.value = b
    for (const p of [...a.results, ...(b?.results ?? [])]) remember(p.row, p.title)
    repsState.value = 'idle'
  } catch (e) { if (year.value === y) repsState.value = 'error' }
  nextTick(() => yearStrip.value?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest', inline: 'center' }))
}
async function explain() {
  aiState.value = 'loading'
  const y = year.value
  try {
    const r = await api.shift(props.id, y, (prevReps.value?.results ?? []).map((p) => p.row), reps.value.results.map((p) => p.row))
    if (year.value !== y) return
    ai.value = r; aiState.value = 'done'
  } catch (e) { if (year.value === y) aiState.value = e.status === 503 ? 'unavailable' : 'error' }
}
// 點引用標記：切到該論文所在的年份分頁並捲過去
const flash = ref(null)
function pickCite(row) {
  if (row == null) return
  tab.value = reps.value.results.some((p) => p.row === row) ? 'cur' : 'prev'
  nextTick(() => {
    document.querySelector(`[data-row="${row}"]`)?.scrollIntoView({ block: 'center' })
    flash.value = row; setTimeout(() => (flash.value = null), 1300)
  })
}
const citeIndex = computed(() => Object.fromEntries((ai.value?.cited_rows ?? []).map((r, i) => [r, i + 1])))
const shown = computed(() => (tab.value === 'cur' ? reps.value : prevReps.value))

async function load() {
  error.value = false
  try {
    data.value = await api.timeline(props.id)
    journey.category = props.id
    const qy = Number(route.query.year)
    const init = years.value.some((y) => y.year === qy) ? qy : top3.value[0]?.year ?? years.value.at(-1)?.year
    if (init) { if (qy !== init) router.replace({ query: { ...route.query, year: init } }); else loadYear(init) }
  } catch (e) { error.value = true }
}
watch(() => route.query.year, (v) => { const y = Number(v); if (data.value && y && y !== year.value && years.value.some((k) => k.year === y)) loadYear(y) })
onMounted(load)
</script>
<template>
  <div v-if="error" class="card state"><b>載入 {{ id }} 的時間軸失敗</b>可能是類別不存在，或後端沒有啟動。
    <div class="row" style="justify-content:center;margin-top:12px"><button class="btn" @click="load">重試</button><router-link to="/" class="btn quiet">回首頁選類別</router-link></div>
  </div>
  <div v-else-if="!data" class="stack"><div class="sk" style="height:70px;max-width:520px"></div><div class="sk" style="height:420px"></div></div>
  <div v-else class="stack">
    <header class="spread" style="align-items:flex-end">
      <div>
        <div class="eyebrow">領域時間軸</div>
        <h1>{{ nameOf(id) || id }} <span class="code">{{ id }}</span></h1>
      </div>
      <div class="tiles">
        <div class="tile"><span>論文總數</span><b class="num">{{ num(total) }}</b></div>
        <div class="tile"><span>涵蓋年份</span><b class="num">{{ allYears[0]?.year }}–{{ allYears.at(-1)?.year }}</b></div>
        <div v-if="peak" class="tile"><span>論文最多的一年</span><b class="num">{{ peak.year }}</b></div>
      </div>
    </header>

    <div v-if="range" class="card row" style="padding:10px 16px" data-testid="range-note">
      <span class="chip ai">AI 解讀</span><span>只顯示 {{ range[0] }}–{{ range[1] }} 年。</span>
      <router-link :to="{ path: route.path }" class="btn quiet sm">顯示全部年份</router-link>
    </div>

    <section class="card">
      <div class="spread">
        <div>
          <h3>每年論文數，以及研究重心相對前一年轉了多少</h3>
          <div class="mute">轉向強度 = 今年與去年論文的語意重心差距 ÷ 隨機分組時的差距；虛線 1× 代表和隨機波動差不多。點任一年查看代表論文。</div>
        </div>
        <div v-if="top3.length" class="row" data-testid="top-shifts">
          <span class="mute small">轉向最明顯：</span>
          <button v-for="y in top3" :key="y.year" class="btn sm" :class="year === y.year ? '' : 'ghost'" type="button" @click="select(y.year)">{{ y.year }}・{{ y.shift.ratio.toFixed(1) }}×</button>
        </div>
      </div>
      <v-chart ref="chart" class="chart" :option="option" autoresize @zr:click="onZrClick" role="img" :aria-label="`${id} 每年論文數與轉向強度長條圖`" />
      <div class="yearbar">
        <button class="icon-btn" type="button" aria-label="前一年" @click="step(-1)" :disabled="!year || year === years[0]?.year">‹</button>
        <div class="years" ref="yearStrip" role="group" aria-label="選擇年份">
          <button v-for="y in years" :key="y.year" type="button" class="yr" :aria-pressed="year === y.year" :data-testid="`year-${y.year}`" @click="select(y.year)">
            {{ y.year }}<span v-if="y.incomplete">*</span>
          </button>
        </div>
        <button class="icon-btn" type="button" aria-label="後一年" @click="step(1)" :disabled="!year || year === years.at(-1)?.year">›</button>
      </div>
      <div class="spread mute small" style="margin-top:8px">
        <span v-if="years.some((y) => y.incomplete)">* 2022 年資料不完整，論文數偏低。</span><span v-else></span>
        <details class="tbl">
          <summary>以表格檢視</summary>
          <table class="data num">
            <thead><tr><th>年份</th><th>論文數</th><th>轉向強度</th><th>p 值</th></tr></thead>
            <tbody><tr v-for="y in years" :key="y.year"><td>{{ y.year }}{{ y.incomplete ? '*' : '' }}</td><td>{{ num(y.count) }}</td><td>{{ y.shift ? y.shift.ratio.toFixed(2) + '×' : '—' }}</td><td>{{ y.shift ? fmtP(y.shift.p).replace('p ', '') : '—' }}</td></tr></tbody>
          </table>
        </details>
      </div>
    </section>

    <section v-if="year" class="split">
      <div class="stack" data-testid="reps-wrap">
        <div class="spread">
          <div>
            <h2>{{ tab === 'cur' ? year : year - 1 }} 年的代表論文</h2>
            <div class="mute" v-if="cur">{{ year }} 年共 {{ num(cur.count) }} 篇<template v-if="cur.shift">・相對 {{ cur.shift.prev_year }} 年轉向 <b>{{ cur.shift.ratio.toFixed(2) }}×</b>（{{ strength(cur.shift.ratio) }}，{{ fmtP(cur.shift.p) }}）</template></div>
          </div>
          <div v-if="prevReps" class="seg" role="group" aria-label="切換年份">
            <button type="button" :aria-pressed="tab === 'prev'" @click="tab = 'prev'" data-testid="tab-prev">{{ year - 1 }}（前一年）</button>
            <button type="button" :aria-pressed="tab === 'cur'" @click="tab = 'cur'" data-testid="tab-cur">{{ year }}</button>
          </div>
        </div>
        <div v-if="repsState === 'loading'" class="stack"><div v-for="i in 4" :key="i" class="sk" style="height:92px"></div></div>
        <div v-else-if="repsState === 'error'" class="card state"><b>載入代表論文失敗</b><button class="btn" style="margin-top:8px" @click="loadYear(year)">重試</button></div>
        <div v-else-if="shown" class="stack" data-testid="reps" style="--gap:10px">
          <article v-for="(p, i) in shown.results" :key="p.row" class="paper" :class="{ hot: hot === p.row, flash: flash === p.row }" :data-row="p.row">
            <div class="row" style="align-items:flex-start;flex-wrap:nowrap">
              <span class="rank">{{ i + 1 }}</span>
              <div style="min-width:0;flex:1">
                <router-link :to="`/vertical/${p.row}`" class="paper-title">{{ p.title }}</router-link>
                <div class="paper-meta">{{ authorsShort(p.authors) }}・{{ p.v1 }}</div>
                <div class="paper-foot">
                  <ImportanceBadge :importance="p.importance" />
                  <span class="simbar" title="與該年所有論文語意重心的相似度"><i><b :style="{ width: Math.round(Math.max(0, Math.min(1, p.similarity)) * 100) + '%' }"></b></i>代表性 {{ p.similarity.toFixed(2) }}</span>
                  <span v-if="citeIndex[p.row]" class="chip accent">AI 說明引用 [{{ citeIndex[p.row] }}]</span>
                  <span style="margin-left:auto;display:inline-flex;align-items:center;gap:10px;white-space:nowrap"><a :href="arxivUrl(p.arxiv_id)" target="_blank" rel="noopener" class="small">arXiv ↗</a>
                    <router-link :to="`/vertical/${p.row}`" class="btn ghost sm">追前後脈絡 →</router-link></span>
                </div>
              </div>
            </div>
          </article>
          <div v-if="!shown.results.length" class="card state"><b>這一年沒有可顯示的代表論文</b></div>
          <div class="mute small">排序方式：先取最接近該年語意重心的 20 篇，再依「同年同類別的被引排名」排序。引用資料涵蓋 {{ Math.round((shown.importance_coverage ?? 0) * 100) }}% 的候選論文。</div>
          <QueryInspector :query="shown.query" />
        </div>
      </div>

      <aside class="ai-panel sticky" data-testid="ai-panel">
        <div class="ai-head">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor" aria-hidden="true"><path d="M7 0l1.6 4.4L13 6l-4.4 1.6L7 12 5.4 7.6 1 6l4.4-1.6z"/></svg>
          AI 說明：{{ year - 1 }} → {{ year }} 發生了什麼
        </div>
        <template v-if="aiState === 'idle'">
          <p class="mute">讓 Claude 閱讀這兩年代表論文的摘要，說明研究重心怎麼變。每句話都會標出依據的論文。</p>
          <button class="btn" type="button" :disabled="!reps || !prevReps" @click="explain" data-testid="ai-go">產生說明</button>
          <div v-if="reps && !prevReps" class="mute small" style="margin-top:6px">這是第一個年份，沒有前一年可以比較。</div>
        </template>
        <div v-else-if="aiState === 'loading'" class="stack" aria-live="polite">
          <div class="mute">Claude 正在閱讀 {{ (reps?.results.length ?? 0) + (prevReps?.results.length ?? 0) }} 篇摘要<span class="dots"></span></div>
          <div class="sk" style="height:14px"></div><div class="sk" style="height:14px"></div><div class="sk" style="height:14px;width:70%"></div>
        </div>
        <div v-else-if="aiState === 'unavailable'" class="mute" style="margin-top:8px">AI 服務目前無法使用（離線模式且沒有這一年的快取）。代表論文仍可正常瀏覽。</div>
        <div v-else-if="aiState === 'error'" style="margin-top:8px"><span class="mute">產生失敗。</span> <button class="btn quiet sm" @click="explain">再試一次</button></div>
        <div v-else-if="ai" data-testid="ai-summary">
          <p class="ai-text"><CiteText :text="ai.summary" :rows="ai.cited_rows" :active="hot" @hover="hot = $event" @pick="pickCite" /></p>
          <div class="mute small">點數字可跳到對應的論文。AI 生成內容可能有誤，請核對原文。</div>
          <div class="mute small" style="margin-top:6px">{{ ai.model }}・{{ ai.source === 'cache' ? '來自快取' : '即時產生' }}</div>
        </div>
      </aside>
    </section>
  </div>
</template>
<style scoped>
.code { font-family:var(--mono); font-size:15px; font-weight:500; color:var(--mute); margin-left:6px }
.tiles { display:flex; gap:26px }
.tile span { display:block; font-size:12px; color:var(--mute) }
.tile b { font-size:20px }
.yearbar { display:flex; align-items:center; gap:8px; margin-top:4px }
.years { display:flex; gap:4px; overflow-x:auto; flex:1; padding:3px; scrollbar-width:thin }
.yr { flex:none; border:1px solid transparent; background:transparent; color:var(--ink-2); padding:4px 9px; border-radius:7px; font-size:13px; font-variant-numeric:tabular-nums }
.yr:hover { background:var(--surface-2) }
.yr[aria-pressed="true"] { background:var(--accent); color:var(--accent-ink); font-weight:700 }
.tbl { text-align:right }
.tbl summary { cursor:pointer }
.tbl table { margin-top:8px; min-width:360px }
.stack[style*="--gap"] > * + * { margin-top:var(--gap) }
@media (max-width:900px) { .tiles { gap:16px } }
</style>
