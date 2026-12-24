<script setup>
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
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
import { llmState, AI } from '../lib/llm.js'
import { paperItem } from '../lib/library.js'
import { setTitle } from '../lib/title.js'
import SaveButton from '../components/SaveButton.vue'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'
import ShiftCard from '../components/ShiftCard.vue'
import ShiftExplainer from '../components/ShiftExplainer.vue'
import EraStrip from '../components/EraStrip.vue'
import TermsText from '../components/TermsText.vue'

use([CanvasRenderer, BarChart, GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, AxisPointerComponent, TitleComponent])
const props = defineProps({ type: String, id: String }) // type：category 或 author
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
const aiState = ref('idle') // idle | loading | done | unavailable（離線且沒有快取）| error（暫時失敗，可重試）
const hot = ref(null)
const chart = ref(null)
const yearStrip = ref(null)
const showEx = ref(false)
// 用詞依據：標題（預設）或標題＋摘要；只影響轉變詞與時期 label，轉向程度仍依標題向量
const textMode = computed(() => (route.query.text === 'title_abstract' ? 'title_abstract' : 'title'))
const textPending = ref(false)
const textNote = ref('')
const MISSING_NOTE = '這個類別尚未建立摘要詞表，仍依標題計算。'
const absOn = computed(() => data.value?.entity?.text === 'title_abstract')
const GRID_L = 52, GRID_R = 16 // 圖表左右留白；時期條與年份按鈕要用同樣的數字才會對齊
const isAuthor = computed(() => props.type === 'author')
const entity = computed(() => data.value?.entity ?? {})
const name = computed(() => (isAuthor.value ? entity.value.label || '作者' : nameOf(props.id) || props.id))
const saveItem = computed(() => ({ kind: props.type, key: props.id, label: isAuthor.value ? name.value : props.id }))
const minCompare = computed(() => entity.value.compare_min_papers ?? 20)

// 後端只回有論文的年份；中間的空缺補 0 篇，橫軸的間距才等於實際年數
const allYears = computed(() => {
  const ys = data.value?.years ?? [], out = []
  for (const y of ys) {
    for (let v = (out.at(-1)?.year ?? y.year) + 1; v < y.year; v++) out.push({ year: v, count: 0, shift: null, incomplete: false })
    out.push(y)
  }
  return out
})
// 首頁的 AI 解析可以帶年份範圍進來，只顯示那一段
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
const incompleteYears = computed(() => years.value.filter((y) => y.incomplete).map((y) => y.year))
const fmtP = (p) => (p <= 0.001 ? 'p ≤ 0.001' : `p = ${p.toFixed(3)}`)

// 轉向程度三級（契約 C1 的 level；舊快取沒有 level 時依同一規則推算）
const LEVEL = { major: '明顯轉向', moderate: '有變化', stable: '平穩' }
const LV_OPACITY = { major: 1, moderate: 0.6, stable: 0.3 }
const levelOf = (s) => (!s ? null : s.level ?? (s.ratio >= 3 && s.p <= 0.01 ? 'major' : s.ratio >= 1.5 && s.p <= 0.05 ? 'moderate' : 'stable'))
// 用詞變化：「↓ recurrent → ↑ transformer · bert」
function termsText(t, n = 3) {
  if (!t) return ''
  const d = (t.down ?? []).slice(0, n), u = (t.up ?? []).slice(0, n)
  return [d.length ? '↓ ' + d.join(' · ') : '', u.length ? '↑ ' + u.join(' · ') : ''].filter(Boolean).join(' → ')
}
const yoyOf = (y) => {
  const p = y && allYears.value.find((v) => v.year === y.year - 1)
  return p && p.count > 0 ? (y.count - p.count) / p.count : null
}
const fmtYoy = (d) => `${d >= 0 ? '+' : '−'}${Math.round(Math.abs(d) * 100)}%`
const esc = (s) => String(s).replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[ch])
const curLevel = computed(() => levelOf(cur.value?.shift))
const curTerms = computed(() => termsText(cur.value?.shift?.terms))
// 標題旁的快捷按鈕：明顯轉向的年份（沒有時退到「有變化」），依倍數取前 3
const notable = computed(() => {
  const m = ranked.value.filter((y) => levelOf(y.shift) === 'major')
  return (m.length ? m : ranked.value.filter((y) => levelOf(y.shift) === 'moderate')).slice(0, 3)
})
const firstUp = (y) => y.shift?.terms?.up?.[0]

// 時期：裁到目前顯示的年份；n = 這段在圖上佔幾個年份
const yearNums = computed(() => years.value.map((y) => y.year))
const shownEras = computed(() => {
  const ys = yearNums.value
  return (data.value?.eras ?? []).map((e) => {
    const inside = ys.filter((v) => v >= e.from && v <= e.to)
    return inside.length ? { ...e, from: inside[0], to: inside.at(-1), n: inside.length } : null
  }).filter(Boolean)
})

const showEras = computed(() => shownEras.value.length > 1 || (shownEras.value[0]?.label ?? []).length > 0)

const option = computed(() => {
  void isDark.value // 主題切換時重新讀顏色
  const c = { count: cssVar('--series-count'), shift: cssVar('--series-shift'), grid: cssVar('--grid'), axis: cssVar('--axis'), mute: cssVar('--mute'), ink: cssVar('--ink'), surface: cssVar('--surface'), band: cssVar('--accent-soft'), line: cssVar('--line'), lineStrong: cssVar('--line-strong') }
  const xs = years.value.map((y) => String(y.year))
  // 時期色帶（隔段上色，與時期條一致）＋選定年份
  const eraBands = shownEras.value.map((e, i) => (i % 2 ? [{ xAxis: String(e.from), itemStyle: { color: c.lineStrong, opacity: 0.28 } }, { xAxis: String(e.to) }] : null)).filter(Boolean)
  const sel = year.value ? [[{ xAxis: String(year.value), itemStyle: { color: c.band, opacity: 0.9 } }, { xAxis: String(year.value) }]] : []
  const mark = { silent: true, data: [...eraBands, ...sel] }
  const axisX = (i, show) => ({ type: 'category', gridIndex: i, data: xs, axisTick: { show: false }, axisLine: { lineStyle: { color: c.axis } }, axisLabel: { show, color: c.mute, fontSize: 12, formatter: (v) => (years.value.find((y) => String(y.year) === v)?.incomplete ? v + '*' : v) } })
  const axisY = (i, name, fmt) => ({ type: 'value', gridIndex: i, name, nameTextStyle: { color: c.mute, fontSize: 12, align: 'left', padding: [0, 0, 0, -38] }, splitNumber: 3, axisLabel: { show: !!fmt, color: c.mute, fontSize: 12, formatter: fmt }, splitLine: { lineStyle: { color: c.grid } } })
  return {
    animationDuration: 300,
    textStyle: { fontFamily: 'inherit' },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: c.line, opacity: 0.35 } },
      backgroundColor: c.surface, borderColor: c.line, textStyle: { color: c.ink, fontSize: 13 },
      extraCssText: 'max-width:320px;white-space:normal',
      formatter: (ps) => {
        const y = years.value[ps[0].dataIndex]
        const s = y.shift, d = yoyOf(y)
        let h = `<b>${y.year} 年</b>${y.incomplete ? '（資料不完整）' : ''}<br/>論文 <b>${num(y.count)}</b> 篇` + (d != null ? `・年增 ${fmtYoy(d)}` : '')
        if (!s) return h + (y.count ? `<br/><span style="opacity:.7">${isAuthor.value ? '篇數太少，不計算轉向程度' : '無前一年可比較'}</span>` : '')
        const lv = levelOf(s)
        // 每個詞不斷行（避免 pre-trained 在連字號處折開）
        const abs = s.abstract_terms ?? []
        const word = (w) => `<span style="white-space:nowrap${abs.includes(w) ? ';text-decoration:underline dotted' : ''}">${esc(w)}</span>`
        const t = [['↓', s.terms?.down], ['↑', s.terms?.up]].filter(([, ws]) => ws?.length)
          .map(([a, ws]) => `${a} ` + ws.slice(0, 3).map(word).join(' · ')).join(' → ')
        h += `<br/><b>${LEVEL[lv]}</b>${lv === 'major' ? ` <span style="color:${c.shift}">▲</span>` : ''}<span style="opacity:.7">（相對 ${s.prev_year} 年）</span>`
        if (termsText(s.terms)) h += `<br/>${t}`
        return h + `<br/><span style="opacity:.7">倍數 ${s.ratio.toFixed(2)}×・${fmtP(s.p)}</span>`
      },
    },
    grid: [{ left: GRID_L, right: GRID_R, top: 28, height: 128 }, { left: GRID_L, right: GRID_R, top: 188, height: 104 }],
    xAxis: [axisX(0, false), axisX(1, false)], // 年份標籤由下方對齊的年份按鈕代替
    yAxis: [axisY(0, '論文數', (v) => compact(v)), axisY(1, '轉向程度', null)],
    series: [
      { name: '論文數', type: 'bar', xAxisIndex: 0, yAxisIndex: 0, barMaxWidth: 22, markArea: mark,
        data: years.value.map((y) => ({ value: y.count, itemStyle: { color: c.count, opacity: y.incomplete ? 0.4 : 1, borderRadius: [4, 4, 0, 0], decal: y.incomplete ? { symbol: 'rect', dashArrayX: [1, 0], dashArrayY: [2, 3], rotation: -Math.PI / 4, color: c.surface } : undefined } })) },
      { name: '轉向程度', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 22, markArea: mark,
        label: { show: true, position: 'top', color: c.shift, fontSize: 10, formatter: (p) => (levelOf(years.value[p.dataIndex].shift) === 'major' ? '▲' : '') },
        markLine: { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color: c.axis }, label: { show: false }, data: [{ yAxis: 1 }] },
        data: years.value.map((y) => ({ value: y.shift?.ratio ?? null, itemStyle: { color: c.shift, opacity: (LV_OPACITY[levelOf(y.shift)] ?? 0.3) * (y.incomplete ? 0.6 : 1), borderRadius: [4, 4, 0, 0] } })) },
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
      if (y?.count) select(y.year)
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
  let j = i + d
  while (years.value[j] && !years.value[j].count) j += d // 跳過沒有論文的年份
  const n = years.value[j]
  if (n) select(n.year)
}
function setJourney() { journey.entity = { type: props.type, id: props.id, label: isAuthor.value ? name.value : props.id } }
async function loadYear(y) {
  year.value = y
  setJourney(); journey.year = y
  reps.value = null; prevReps.value = null; ai.value = null; aiState.value = 'idle'; tab.value = 'cur'; repsState.value = 'loading'
  try {
    const hasPrev = allYears.value.some((v) => v.year === y - 1 && v.count > 0)
    const [a, b] = await Promise.all([api.representatives(props.type, props.id, y), hasPrev ? api.representatives(props.type, props.id, y - 1).catch(() => null) : null])
    if (year.value !== y) return
    reps.value = a; prevReps.value = b
    for (const p of [...a.results, ...(b?.results ?? [])]) remember(p.row, p.title)
    repsState.value = 'idle'
    enrichReps(y)
  } catch (e) { if (year.value === y) repsState.value = 'error' }
  nextTick(() => yearStrip.value?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest', inline: 'center' }))
}
// 沒有引用資料的代表論文（importance.source = none）即時補抓，只更新標章、不改順序；失敗時靜默
async function enrichReps(y) {
  const lists = [reps.value, prevReps.value].filter(Boolean)
  const list = lists.flatMap((l) => l.results)
  const need = [...new Set(list.filter((p) => !p.importance || p.importance.source === 'none').map((p) => p.row))].slice(0, 60)
  if (!need.length) return
  try {
    const r = await api.enrich(need)
    if (year.value !== y || !r?.importance) return
    for (const p of list) {
      const im = r.importance[String(p.row)]
      if (im && need.includes(p.row)) p.importance = im
    }
  } catch (e) { /* 補抓失敗不影響瀏覽 */ }
}
async function explain() {
  aiState.value = 'loading'
  const y = year.value
  try {
    // 一律送標題模式的詞，切換用詞依據不影響解讀的快取
    const s = cur.value?.shift
    const r = await api.shift(props.type, props.id, y, (prevReps.value?.results ?? []).map((p) => p.row), reps.value.results.map((p) => p.row), s?.terms_title ?? s?.terms ?? null)
    if (year.value !== y) return
    ai.value = r; aiState.value = 'done'
  } catch (e) { if (year.value === y) aiState.value = llmState(e) }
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
const titleOf = computed(() => Object.fromEntries([...(reps.value?.results ?? []), ...(prevReps.value?.results ?? [])].map((p) => [p.row, p.title])))
const shown = computed(() => (tab.value === 'cur' ? reps.value : prevReps.value))
const shownYear = computed(() => (tab.value === 'cur' ? year.value : year.value - 1))
// 給 QueryInspector 寫白話句用的脈絡（鍵名依 lib/query.js 的 describeQuery）
const inspectorCtx = computed(() => ({ shown: shown.value?.results.length ?? 0, rankBy: shown.value?.rank_by ?? 'importance', importanceCoverage: shown.value?.importance_coverage ?? null, authorName: isAuthor.value ? name.value : null }))

// 兩段時間比較（契約 C1 /timeline/compare）
const cmp = ref({ a: [null, null], b: [null, null] })
const cmpRes = ref(null)
const cmpState = ref('idle') // idle | loading | done | error
const cmpErr = ref('')
const cmpEl = ref(null)
let cmpSeq = 0
const cmpValid = computed(() => {
  const [a0, a1] = cmp.value.a, [b0, b1] = cmp.value.b
  return [a0, a1, b0, b1].every(Number.isFinite) && a0 <= a1 && a1 < b0 && b0 <= b1
})
const spanText = (f, t) => (f === t ? `${f}` : `${f}–${t}`)
function setCompare(a, b) { cmp.value = { a: [a.from, a.to], b: [b.from, b.to] } }
function defaultCompare() {
  const e = shownEras.value, ys = yearNums.value
  ++cmpSeq // 讓還在路上的比較結果作廢，不會蓋掉重設後的表單
  cmpRes.value = null; cmpState.value = 'idle'
  if (e.length >= 2) return setCompare(e.at(-2), e.at(-1))
  if (ys.length < 2) return
  // 沒有時期時，依論文數切成前後兩半（作者常有早年零星幾篇，切年數會讓 A 段太少）
  let mid = 1, sum = 0
  const half = years.value.reduce((t, y) => t + y.count, 0) / 2
  years.value.some((y, i) => { sum += y.count; mid = i + 1; return sum >= half })
  mid = Math.min(Math.max(mid, 1), ys.length - 1)
  cmp.value = { a: [ys[0], ys[mid - 1]], b: [ys[mid], ys.at(-1)] }
  // 作者每年篇數少，逐年轉向多半不顯著；前後期的用詞差異直接算好
  if (isAuthor.value && years.value.slice(0, mid).reduce((t, y) => t + y.count, 0) >= minCompare.value) runCompare()
}
const eraPairs = computed(() => shownEras.value.slice(1).map((e, i) => ({ a: shownEras.value[i], b: e })))
async function runCompare() {
  if (!cmpValid.value) return
  const a = [...cmp.value.a], b = [...cmp.value.b], seq = ++cmpSeq
  cmpState.value = 'loading'; cmpErr.value = ''
  try {
    const r = await api.compare(props.type, props.id, a, b, absOn.value ? 'title_abstract' : 'title')
    if (seq !== cmpSeq) return
    cmpRes.value = r; cmpState.value = 'done'
  } catch (e) {
    if (seq !== cmpSeq) return
    cmpRes.value = null; cmpState.value = 'error'
    cmpErr.value = e.status === 400 ? `每段至少 ${minCompare.value} 篇，且 A 須早於 B。` : e.status === 404 ? isAuthor.value ? '找不到這位作者。' : '找不到這個類別。' : e.status === 409 ? MISSING_NOTE : '比較失敗。'
  }
}
function pickPair(p) { setCompare(p.a, p.b); runCompare() }
// 點時期條：和相鄰時期比較（第一段和下一段比，其他和前一段比）
function pickEra(i) {
  const e = shownEras.value
  if (e.length < 2) return
  const j = Math.max(1, i)
  pickPair({ a: e[j - 1], b: e[j] })
  nextTick(() => cmpEl.value?.scrollIntoView({ block: 'nearest' }))
}
// 只在顯示的年份或時期真的變了才重設（換選定年份不重設）
watch(() => yearNums.value.join(',') + '|' + shownEras.value.map((e) => `${e.from}-${e.to}`).join(','), defaultCompare)

let alive = true // 載入期間離開這一頁的話，不要再改下一頁的網址、標題與麵包屑
onUnmounted(() => { alive = false })
async function load() {
  error.value = false
  try {
    const d = await api.timeline(props.type, props.id, textMode.value)
    if (!alive) return
    data.value = d
    checkText()
    setJourney()
    setTitle(`${isAuthor.value ? name.value : props.id} 時間軸`)
    syncYear()
  } catch (e) { error.value = true }
}
// 依網址選年份；沒有指定，或不在顯示的範圍內時，選轉向倍數最大的完整年份
function syncYear() {
  const want = Number(route.query.year)
  const y = years.value.some((v) => v.year === want) ? want : top3.value[0]?.year ?? years.value.at(-1)?.year
  if (!y) return
  if (y !== want) router.replace({ query: { ...route.query, year: y } })
  else if (y !== year.value) loadYear(y)
}
// 詞表不存在（類別太大又沒有預先建好）時後端退回標題模式：把切換鈕切回「標題」並說明
function checkText() {
  const e = data.value?.entity
  textNote.value = e?.abstract_status === 'missing' ? MISSING_NOTE : ''
  if (e?.text_requested === 'title_abstract' && e.text !== 'title_abstract') setText('title')
}
function setText(m) {
  const { text, ...rest } = route.query
  if ((text === 'title_abstract' ? 'title_abstract' : 'title') === m) return
  router.replace({ query: m === 'title' ? rest : { ...rest, text: m } })
}
// 切換用詞依據：只重抓時間軸（轉變詞），不重載代表論文；比較結果也依新模式重算
watch(textMode, async (m) => {
  if (!data.value || data.value.entity?.text === m) return
  textPending.value = true
  try {
    data.value = await api.timeline(props.type, props.id, m)
    checkText()
    if (cmpState.value === 'done') runCompare()
  } catch (e) { textNote.value = '切換失敗，請再試一次。' } finally { textPending.value = false }
})
watch(() => [route.query.year, route.query.from, route.query.to], () => { if (data.value && route.params.id === props.id) syncYear() })
onMounted(load)
</script>
<template>
  <div v-if="error" class="panel state"><b>{{ isAuthor ? '作者' : id + ' ' }}時間軸載入失敗</b>{{ isAuthor ? '找不到這位作者，或作者索引尚未建立' : '類別不存在或後端未啟動' }}。
    <div class="row" style="justify-content:center;margin-top:12px"><button class="btn" @click="load">重試</button><router-link to="/" class="btn quiet">回首頁</router-link></div>
  </div>
  <div v-else-if="!data" class="stack"><div class="sk" style="height:58px;max-width:520px"></div><div class="sk" style="height:430px"></div></div>
  <div v-else class="stack">
    <header class="ehead">
      <div>
        <div class="name"><h1>{{ name }} <span v-if="!isAuthor" class="code">{{ id }}</span></h1><SaveButton :item="saveItem" :what="isAuthor ? '作者' : '類別'" /></div>
        <div class="mute num sub">
          <span>{{ num(total) }} 篇</span><span>{{ allYears[0]?.year }}–{{ allYears.at(-1)?.year }}</span>
          <span v-if="peak">論文數高峰 {{ peak.year }} 年</span>
          <span v-if="entity.author?.labels?.length">主要類別
            <router-link v-for="l in entity.author.labels" :key="l" :to="`/timeline/category/${l}`" class="chip code" :title="nameOf(l)">{{ l }}</router-link></span>
        </div>
      </div>
      <div v-if="notable.length" class="row" data-testid="top-shifts">
        <span class="mute small">{{ levelOf(notable[0].shift) === 'major' ? '明顯轉向' : '有變化' }}</span>
        <button v-for="y in notable" :key="y.year" class="btn sm" :class="year === y.year ? '' : 'quiet'" type="button" @click="select(y.year)">{{ y.year }}<template v-if="firstUp(y)">　↑ {{ firstUp(y) }}</template></button>
      </div>
    </header>

    <div v-if="range" class="panel row" style="padding:8px 16px" data-testid="range-note">
      <span>只顯示 {{ range[0] }}–{{ range[1] }}</span>
      <router-link :to="{ query: { ...route.query, from: undefined, to: undefined } }" class="btn quiet sm">全部年份</router-link>
    </div>

    <section class="panel">
      <div class="spread">
        <div class="legend mute small">
          <span><i class="sw count"></i>論文數</span>
          <span><i class="sw major"></i>明顯轉向 <span class="tri">▲</span></span>
          <span><i class="sw moderate"></i>有變化</span>
          <span><i class="sw stable"></i>平穩</span>
          <span><i class="sw dash"></i>隨機基準（1×）</span>
          <button class="link-btn" type="button" data-testid="shift-explain" :aria-expanded="showEx" @click="showEx = !showEx">計算方式</button>
        </div>
        <div class="row small text-mode" data-testid="text-mode">
          <span v-if="textPending" class="mute">計算中<span class="dots"></span></span>
          <span v-else-if="textNote" class="mute" data-testid="text-note">{{ textNote }}</span>
          <span v-else-if="absOn" class="mute"><span class="from-abs">虛線底線</span>：加入摘要後才出現的詞</span>
          <span class="mute">用詞依據</span>
          <div class="seg sm" role="group" aria-label="用詞依據">
            <button type="button" data-testid="text-title" :aria-pressed="textMode === 'title'" :disabled="textPending" @click="setText('title')">標題</button>
            <button type="button" data-testid="text-abs" :aria-pressed="textMode === 'title_abstract'" :disabled="textPending" @click="setText('title_abstract')">標題＋摘要</button>
          </div>
        </div>
      </div>
      <ShiftExplainer v-if="showEx" :n-perm="data.entity?.n_perm ?? 1000" @close="showEx = false" />
      <EraStrip v-if="showEras" :eras="shownEras" :total="years.length" :first="allYears[0]?.year" :left="GRID_L" :right="GRID_R" @pick="pickEra" />
      <v-chart ref="chart" class="chart" :option="option" autoresize @zr:click="onZrClick" role="img" :aria-label="`${name} 每年論文數與轉向程度`" />
      <div class="yearbar" :style="{ '--gl': GRID_L + 'px', '--gr': GRID_R + 'px' }">
        <div class="steps">
          <button type="button" aria-label="前一年" @click="step(-1)" :disabled="!year || year === years[0]?.year">‹</button>
          <button type="button" aria-label="後一年" @click="step(1)" :disabled="!year || year === years.at(-1)?.year">›</button>
        </div>
        <div class="years num" ref="yearStrip" role="group" aria-label="選擇年份">
          <button v-for="y in years" :key="y.year" type="button" class="yr" :class="levelOf(y.shift)" :aria-pressed="year === y.year" :data-testid="`year-${y.year}`" :disabled="!y.count" @click="select(y.year)">{{ y.year }}<span v-if="y.incomplete">*</span></button>
        </div>
      </div>
      <div class="spread mute small" style="margin-top:8px;align-items:flex-start">
        <span><template v-if="incompleteYears.length">* {{ incompleteYears.join('、') }} 年資料不完整，論文數偏低。</template></span>
        <details class="tbl">
          <summary>以表格檢視</summary>
          <div class="scroll"><table class="data num">
            <thead><tr><th>年份</th><th>論文數</th><th>年增</th><th>轉向程度</th><th>倍數</th><th>p 值</th><th class="tt">用詞變化</th></tr></thead>
            <tbody><tr v-for="y in years" :key="y.year">
              <td>{{ y.year }}{{ y.incomplete ? '*' : '' }}</td><td>{{ num(y.count) }}</td><td>{{ yoyOf(y) != null ? fmtYoy(yoyOf(y)) : '—' }}</td>
              <td>{{ y.shift ? LEVEL[levelOf(y.shift)] : '—' }}</td><td>{{ y.shift ? y.shift.ratio.toFixed(2) + '×' : '—' }}</td>
              <td>{{ y.shift ? fmtP(y.shift.p).replace('p ', '') : '—' }}</td><td class="tt"><TermsText v-if="termsText(y.shift?.terms)" :terms="y.shift.terms" :abs="y.shift.abstract_terms" /><template v-else>—</template></td>
            </tr></tbody>
          </table></div>
        </details>
      </div>
    </section>

    <section v-if="year" class="split">
      <div data-testid="reps-wrap">
        <div class="yhead">
          <div class="yleft">
            <h2>{{ shownYear }} 年代表論文</h2>
            <span v-if="cur" class="mute num" data-testid="year-count">{{ cur.year }} 年論文數 {{ num(cur.count) }} 篇<template v-if="cur.incomplete">（資料不完整）</template><template v-else-if="yoyOf(cur) != null">，年增 {{ fmtYoy(yoyOf(cur)) }}</template></span>
          </div>
          <div v-if="prevReps" class="seg sm" role="group" aria-label="切換年份">
            <button type="button" :aria-pressed="tab === 'prev'" @click="tab = 'prev'" data-testid="tab-prev">{{ year - 1 }}</button>
            <button type="button" :aria-pressed="tab === 'cur'" @click="tab = 'cur'" data-testid="tab-cur">{{ year }}</button>
          </div>
        </div>
        <div v-if="cur?.shift" class="shift-line" data-testid="shift-line" :title="`倍數 ${cur.shift.ratio.toFixed(2)}×・${fmtP(cur.shift.p)}・相對 ${cur.shift.prev_year} 年`">
          <b>{{ year }} {{ LEVEL[curLevel] }}</b><span v-if="curLevel === 'major'" class="tri"> ▲</span><template v-if="curTerms">：<TermsText :terms="cur.shift.terms" :abs="cur.shift.abstract_terms" /></template>
        </div>
        <div v-else-if="isAuthor && cur && !cur.incomplete && cur.count < (entity.min_papers ?? 5)" class="shift-line mute">這一年少於 {{ entity.min_papers ?? 5 }} 篇，不計算轉向程度。</div>
        <div v-if="repsState === 'loading'" class="stack" style="margin-top:12px"><div v-for="i in 4" :key="i" class="sk" style="height:78px"></div></div>
        <div v-else-if="repsState === 'error'" class="panel state" style="margin-top:12px"><b>代表論文載入失敗</b><button class="btn" style="margin-top:8px" @click="loadYear(year)">重試</button></div>
        <div v-else-if="shown" data-testid="reps">
          <QueryInspector :query="shown.query" purpose="reps" :context="inspectorCtx" />
          <div v-if="shown.results.length" class="list">
            <article v-for="(p, i) in shown.results" :key="p.row" class="paper" :class="{ hot: hot === p.row, flash: flash === p.row }" :data-row="p.row">
              <div class="paper-in">
                <span class="rank">{{ i + 1 }}</span>
                <div>
                  <router-link :to="`/vertical/${p.row}`" class="paper-title">{{ p.title }}</router-link>
                  <div class="paper-meta">{{ authorsShort(p.authors) }}・<span class="nb">{{ p.v1 }}</span></div>
                  <div class="paper-foot">
                    <ImportanceBadge :importance="p.importance" />
                    <span class="simbar" title="與當年主題重心的相似度"><i><b :style="{ width: Math.round(Math.max(0, Math.min(1, p.similarity)) * 100) + '%' }"></b></i>相似度 {{ p.similarity.toFixed(2) }}</span>
                    <span v-if="citeIndex[p.row]" class="chip accent" :title="`轉向解讀的引用 [${citeIndex[p.row]}]`">解讀 [{{ citeIndex[p.row] }}]</span>
                    <span class="links"><a :href="arxivUrl(p.arxiv_id)" target="_blank" rel="noopener">arXiv ↗</a><router-link :to="`/vertical/${p.row}`">查前後研究 →</router-link></span>
                  </div>
                </div>
                <SaveButton :item="paperItem(p)" />
              </div>
            </article>
          </div>
          <div v-else class="panel state"><b>這一年沒有代表論文</b></div>
        </div>
      </div>

      <aside class="panel ai" data-testid="ai-panel">
        <h2>轉向解讀 <span class="mute num">{{ year - 1 }} → {{ year }}</span></h2>
        <template v-if="aiState === 'idle'">
          <p class="mute">依兩年代表論文的摘要，整理研究重心的轉向，每點附引用。</p>
          <button class="btn" type="button" :disabled="!reps || !prevReps" @click="explain" data-testid="ai-go">AI 解讀</button>
          <div v-if="reps && !prevReps" class="mute small" style="margin-top:6px">前一年沒有論文，無法比較。</div>
        </template>
        <div v-else-if="aiState === 'loading'" class="stack" aria-live="polite">
          <div class="mute">解讀中（{{ (reps?.results.length ?? 0) + (prevReps?.results.length ?? 0) }} 篇摘要）<span class="dots"></span></div>
          <div class="sk" style="height:20px;width:80%"></div>
          <div class="row" style="flex-wrap:nowrap"><div class="sk" style="height:96px;flex:1"></div><div class="sk" style="height:96px;flex:1"></div></div>
        </div>
        <div v-else-if="aiState === 'unavailable'" class="mute" style="margin-top:8px" data-testid="ai-off">AI 解讀無法使用（離線且這一年無快取）。</div>
        <div v-else-if="aiState === 'error'" style="margin-top:8px" data-testid="ai-retry"><span class="mute">{{ AI.failed }}。</span> <button class="btn quiet sm" @click="explain">重試</button></div>
        <div v-else-if="ai" data-testid="ai-summary">
          <ShiftCard v-if="ai.headline" :data="ai" :active="hot" :titles="titleOf" @hover="hot = $event" @pick="pickCite" />
          <!-- 只接受結構化的轉向解讀；舊版後端（v1）只回純文字段落，不再直接顯示，改提示重啟 -->
          <div v-else class="state" data-testid="ai-outdated"><b>後端版本過舊</b>回應缺少結構化欄位。請重啟後端（<code>uvicorn app.backend.main:app</code>）後再試。</div>
        </div>
      </aside>
    </section>

    <section ref="cmpEl" class="panel" data-testid="compare">
      <div class="spread">
        <div>
          <h2>兩段時間比較</h2>
          <div class="mute small">比較{{ absOn ? '標題與摘要' : '標題' }}用詞：↓ A 較常見，↑ B 較常見。</div>
        </div>
        <div v-if="eraPairs.length" class="row">
          <span class="mute small">時期：</span>
          <button v-for="p in eraPairs" :key="p.a.from" class="btn quiet sm" type="button" @click="pickPair(p)">{{ spanText(p.a.from, p.a.to) }} → {{ spanText(p.b.from, p.b.to) }}</button>
        </div>
      </div>
      <form class="cmp-form" @submit.prevent="runCompare">
        <fieldset><legend>A</legend>
          <select v-model.number="cmp.a[0]" aria-label="A 起始年"><option v-for="v in yearNums" :key="v" :value="v">{{ v }}</option></select>–<select v-model.number="cmp.a[1]" aria-label="A 結束年"><option v-for="v in yearNums" :key="v" :value="v">{{ v }}</option></select>
        </fieldset>
        <span class="mute" aria-hidden="true">→</span>
        <fieldset><legend>B</legend>
          <select v-model.number="cmp.b[0]" aria-label="B 起始年"><option v-for="v in yearNums" :key="v" :value="v">{{ v }}</option></select>–<select v-model.number="cmp.b[1]" aria-label="B 結束年"><option v-for="v in yearNums" :key="v" :value="v">{{ v }}</option></select>
        </fieldset>
        <button class="btn sm" type="submit" :disabled="!cmpValid || cmpState === 'loading'" data-testid="compare-go">比較</button>
        <span v-if="!cmpValid" class="mute small">A 須早於 B。</span>
      </form>
      <div v-if="cmpState === 'loading'" class="sk" style="height:58px;margin-top:12px"></div>
      <div v-else-if="cmpState === 'error'" class="mute small" style="margin-top:10px">{{ cmpErr }} <button class="btn quiet sm" type="button" @click="runCompare">重試</button></div>
      <div v-else-if="cmpRes" class="cmp-res" data-testid="compare-result">
        <div class="mute small num">A {{ spanText(cmpRes.a.from, cmpRes.a.to) }}・{{ num(cmpRes.a.count) }} 篇 → B {{ spanText(cmpRes.b.from, cmpRes.b.to) }}・{{ num(cmpRes.b.count) }} 篇</div>
        <div class="cmp-line"><b class="dn" aria-label="A 較常見">↓</b><span v-for="t in cmpRes.terms?.down ?? []" :key="t" class="chip" :class="{ 'from-abs': cmpRes.abstract_terms?.includes(t) }" :title="cmpRes.abstract_terms?.includes(t) ? '加入摘要後才出現' : undefined">{{ t }}</span><span v-if="!(cmpRes.terms?.down ?? []).length" class="mute small">無明顯用詞</span></div>
        <div class="cmp-line"><b class="up" aria-label="B 較常見">↑</b><span v-for="t in cmpRes.terms?.up ?? []" :key="t" class="chip accent" :class="{ 'from-abs': cmpRes.abstract_terms?.includes(t) }" :title="cmpRes.abstract_terms?.includes(t) ? '加入摘要後才出現' : undefined">{{ t }}</span><span v-if="!(cmpRes.terms?.up ?? []).length" class="mute small">無明顯用詞</span></div>
      </div>
    </section>
  </div>
</template>
<style scoped>
.ehead { display:flex; justify-content:space-between; align-items:flex-end; gap:14px 24px; flex-wrap:wrap }
.name { display:flex; flex-wrap:wrap; align-items:center; gap:6px 14px }
.code { font-family:var(--mono); font-size:16px; font-weight:500; color:var(--mute); margin-left:4px }
.sub { display:flex; flex-wrap:wrap; gap:2px 16px; margin-top:4px; font-size:13.5px }
.sub .chip { margin-left:4px }
.legend { display:flex; flex-wrap:wrap; align-items:center; gap:4px 14px }
.sw { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:5px; vertical-align:-1px; background:var(--series-shift) }
.sw.count { background:var(--series-count) }
.sw.moderate { opacity:.6 }
.sw.stable { opacity:.3 }
.sw.dash { width:14px; height:0; border-radius:0; border-top:1.5px dashed var(--mute); background:none; vertical-align:3px }
.tri { color:var(--series-shift); font-size:12px }
.text-mode { gap:8px }
.chart { width:100%; height:296px }
/* 年份按鈕就是圖的橫軸：左右留白與圖表相同，每格寬度等於一根長條 */
.yearbar { position:relative; padding-left:var(--gl); padding-right:var(--gr) }
.years { display:flex }
.yr { flex:1 1 0; min-width:0; border:0; border-radius:4px; background:transparent; color:var(--mute); padding:5px 0; font-size:12px; text-align:center; letter-spacing:-.02em }
.yr.major { color:var(--ink); font-weight:700 }
.yr:disabled { opacity:.45; pointer-events:none }
.yr:hover { background:var(--surface-2); color:var(--ink) }
.yr[aria-pressed="true"] { background:var(--ink); color:var(--surface); font-weight:700 }
.steps { position:absolute; left:0; top:2px; display:flex }
.steps button { width:24px; height:24px; border:0; background:none; color:var(--ink-2); font-size:17px; line-height:1; padding:0; border-radius:4px }
.steps button:hover { background:var(--surface-2) } .steps button:disabled { opacity:.3 }
.tbl { text-align:right; min-width:0; max-width:100% } .tbl .scroll { overflow-x:auto }
.tbl summary { cursor:pointer }
.tbl table { margin-top:8px; min-width:360px }
.tbl th, .tbl td { white-space:nowrap }
.tbl .tt { text-align:left; min-width:200px; max-width:280px; white-space:normal }
.split { display:grid; grid-template-columns:minmax(0,1.55fr) minmax(0,1fr); gap:28px; align-items:start; margin-top:28px }
.yhead { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:6px 12px }
.yleft { display:flex; flex-wrap:wrap; align-items:baseline; gap:0 14px }
.shift-line { margin-top:2px; font-size:14.5px; color:var(--ink-2) }
.shift-line b { color:var(--ink) }
[data-testid="reps"] .qi { margin:8px 0 10px }
.links { margin-left:auto; display:inline-flex; gap:14px; white-space:nowrap; font-weight:600 }
.ai { position:sticky; top:76px }
.ai h2 .mute { font-size:14px; font-weight:400; margin-left:4px }
.cmp-form { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-top:12px }
.cmp-form fieldset { display:inline-flex; align-items:center; gap:4px; border:0; margin:0; padding:0 }
.cmp-form legend { float:left; margin-right:6px; font-size:12.5px; font-weight:700; color:var(--mute) }
.cmp-form select { font:inherit; font-size:13.5px; padding:4px 6px; border:1px solid var(--line-strong); border-radius:var(--radius-sm); background:var(--surface); color:var(--ink); font-variant-numeric:tabular-nums }
.cmp-res { margin-top:12px; display:grid; gap:6px }
.cmp-line { display:flex; flex-wrap:wrap; align-items:center; gap:6px }
.cmp-line b { width:16px; text-align:center }
.cmp-line .dn { color:var(--mute) }
.cmp-line .up { color:var(--accent) }
@media (max-width:1000px) { .split { grid-template-columns:minmax(0,1fr) } .ai { position:static } }
@media (max-width:860px) {
  /* 年份放不下時改成可橫向捲動的一列，不再與長條對齊 */
  .yearbar { padding:0; display:flex; gap:4px } .steps { position:static }
  .years { overflow-x:auto; scrollbar-width:thin } .yr { flex:none; padding:5px 9px; font-size:13px; letter-spacing:0 }
}
</style>
