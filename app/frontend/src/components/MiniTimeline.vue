<script setup>
// 首頁的迷你時間軸：每年論文數（各列自己的最大值為滿格）、明顯轉向的年份、各時期的代表用詞。
// 多列疊在一起時共用同一條年份軸，所以橫向可以直接比較轉向發生在哪一年。
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { num } from '../lib/format.js'
const props = defineProps({
  data: Object, // /timeline 的回應；還沒載入時為 null
  from: { type: Number, required: true },
  to: { type: Number, required: true },
  mark: Number, // 點進去會停在這一年
})
const el = ref(null)
const W = ref(700)
let ro
onMounted(() => { ro = new ResizeObserver(([e]) => { W.value = Math.max(240, e.contentRect.width) }); ro.observe(el.value) })
onUnmounted(() => ro?.disconnect())
const H = 74, TOP = 20
const n = computed(() => props.to - props.from + 1)
const step = computed(() => W.value / n.value)
const x = (y) => (y - props.from) * step.value
const bars = computed(() => {
  const ys = (props.data?.years ?? []).filter((y) => y.year >= props.from && y.year <= props.to)
  const max = Math.max(1, ...ys.map((y) => y.count))
  return ys.map((y) => {
    const h = Math.max(1.5, (y.count / max) * (H - TOP))
    return { ...y, x: x(y.year) + step.value * 0.14, w: step.value * 0.72, y: H - h, h, major: y.shift?.level === 'major' && !y.incomplete }
  })
})
// 時期用詞寫在該時期的左上角；太窄就只寫一個詞或不寫
const eras = computed(() => (props.data?.eras ?? []).map((e) => {
  const a = Math.max(e.from, props.from), b = Math.min(e.to, props.to)
  if (a > b) return null
  const w = (b - a + 1) * step.value - 10
  const fit = (s) => s.length * 6.4 <= w
  const two = (e.label ?? []).slice(0, 2).join(' · ')
  const text = fit(two) ? two : (e.label ?? []).slice(0, 2).find(fit) ?? ''
  return { x: x(a), text, first: a === props.from || e === props.data.eras[0] }
}).filter(Boolean))
</script>
<template>
  <svg ref="el" class="mini" :height="H" role="img" :aria-label="`${from} 到 ${to} 年的論文數與轉向年份`">
    <g v-for="(e, i) in eras" :key="i">
      <line v-if="!e.first" :x1="e.x" :x2="e.x" y1="2" :y2="H" class="cut" />
      <text v-if="e.text" :x="e.x + (e.first ? 0 : 5)" y="12" class="era">{{ e.text }}</text>
    </g>
    <rect v-for="b in bars" :key="b.year" :x="b.x" :y="b.y" :width="b.w" :height="b.h" rx="1.5" class="bar" :class="{ major: b.major, inc: b.incomplete, mark: b.year === mark }">
      <title>{{ b.year }} 年：{{ num(b.count) }} 篇{{ b.incomplete ? '（資料不完整）' : b.major ? '，明顯轉向' : '' }}</title>
    </rect>
  </svg>
</template>
<style scoped>
.mini { display:block; width:100%; overflow:visible }
.bar { fill:var(--series-count) }
.bar.major { fill:var(--series-shift) }
.bar.inc { opacity:.45 }
.cut { stroke:var(--line-strong); stroke-width:1; stroke-dasharray:2 3 }
.era { font-size:12px; fill:var(--ink-2); font-family:var(--serif) }
</style>
