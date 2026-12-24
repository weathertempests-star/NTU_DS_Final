<script setup>
// 前後研究的時間圖。橫軸是首次上傳時間，縱軸是與種子的相似度（越上面越相似，種子在最上緣）；
// 圓點大小是被引次數，藍 = 前人研究、青綠 = 後續研究；與種子有引用關係的論文以曲線相連。
// 點標籤是「第一作者 年份」，放不下就略過，滑過或選取時一定顯示標題。
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { firstAuthor, authorsShort, num } from '../lib/format.js'
const props = defineProps({ seed: Object, before: Array, after: Array, hot: [Number, String], sel: [Number, String] })
const emit = defineEmits(['hover', 'pick'])

const el = ref(null)
const W = ref(900)
let ro
onMounted(() => { ro = new ResizeObserver(([e]) => { W.value = Math.max(320, e.contentRect.width) }); ro.observe(el.value) })
onUnmounted(() => ro?.disconnect())
const H = 340, L = 44, R = 18, T = 34, B = 28
const small = computed(() => W.value < 620)

const hasEv = (p) => !!(p.evidence && (p.evidence.cites_seed || p.evidence.cited_by_seed))
const raw = computed(() => [...props.before.map((r) => ({ ...r, side: 'before' })), ...props.after.map((r) => ({ ...r, side: 'after' }))])
const dom = computed(() => {
  const ts = [props.seed.v1_ts, ...raw.value.map((p) => p.v1_ts)]
  const lo = Math.min(...ts), hi = Math.max(...ts)
  const pad = Math.max((hi - lo) * 0.05, 86400 * 60)
  return [lo - pad, hi + pad]
})
const sims = computed(() => {
  const s = raw.value.map((p) => p.similarity)
  if (!s.length) return [0, 1]
  const lo = Math.min(...s), hi = Math.max(...s), pad = Math.max((hi - lo) * 0.12, 0.01)
  return [lo - pad, hi + pad]
})
const x = (ts) => L + ((ts - dom.value[0]) / (dom.value[1] - dom.value[0])) * (W.value - L - R)
const TOP = T + 40 // 種子佔最上緣，其他論文從這裡開始
const y = (s) => TOP + (1 - (s - sims.value[0]) / (sims.value[1] - sims.value[0])) * (H - TOP - B - 10)
// 面積與被引次數的對數成正比
const rad = (p) => { const c = p.importance?.cited_by_count; return c == null ? 4.5 : 4.5 + Math.min(4.6, Math.log10(1 + c)) * 1.9 }
const sx = computed(() => x(props.seed.v1_ts))
const label = (p) => `${firstAuthor(p.authors)} ${String(p.v1 || '').slice(0, 4)}`

const nodes = computed(() => {
  const ns = raw.value.map((p) => ({ ...p, x: x(p.v1_ts), y: y(p.similarity), r: rad(p), ev: hasEv(p), name: label(p) }))
  const boxes = ns.map((n) => ({ x0: n.x - n.r - 1, x1: n.x + n.r + 1, y0: n.y - n.r - 1, y1: n.y + n.r + 1, id: n.row }))
  boxes.push({ x0: sx.value - 26, x1: sx.value + 26, y0: 0, y1: T + 12, id: 'seed' })
  const free = (b, id) => b.x0 >= L && b.x1 <= W.value - 4 && b.y0 >= 4 && b.y1 <= H - B - 1 && !boxes.some((o) => o.id !== id && b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 && b.y1 > o.y0)
  const byWeight = [...ns].sort((a, b) => b.ev - a.ev || b.r - a.r)
  for (const n of byWeight) {
    const w = n.name.length * 6.5, g = n.r + 5
    const spots = [[g, 4, 'start', 0], [-g, 4, 'end', -w], [0, -g, 'middle', -w / 2], [0, g + 9, 'middle', -w / 2]]
    for (const [dx, dy, anchor, off] of spots) {
      const b = { x0: n.x + dx + off, x1: n.x + dx + off + w, y0: n.y + dy - 11, y1: n.y + dy + 3, id: 'l' + n.row }
      if (free(b, n.row)) { boxes.push(b); n.lab = { x: n.x + dx, y: n.y + dy, anchor }; break }
    }
  }
  return ns
})
const edges = computed(() => nodes.value.filter((n) => n.ev).map((n) => ({
  row: n.row, side: n.side, d: `M${sx.value} ${T} C${sx.value} ${T + (n.y - T) * 0.55}, ${n.x} ${T + (n.y - T) * 0.25}, ${n.x} ${n.y - n.r}` })))
const ticks = computed(() => {
  const y0 = new Date(dom.value[0] * 1000).getUTCFullYear() + 1, y1 = new Date(dom.value[1] * 1000).getUTCFullYear()
  const step = Math.max(1, Math.ceil((y1 - y0 + 1) / (small.value ? 6 : 14)))
  const out = []
  for (let yr = y0; yr <= y1; yr += step) out.push({ yr, x: x(Date.UTC(yr, 0, 1) / 1000) })
  return out
})
const yt = computed(() => {
  const [lo, hi] = sims.value, span = hi - lo, step = [0.01, 0.02, 0.05, 0.1, 0.2].find((s) => span / s <= 4) ?? 0.2
  const out = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v)
  return out
})
const tip = computed(() => {
  const n = nodes.value.find((p) => p.row === props.hot)
  if (!n) return null
  if (W.value < 680) { // 點的左右放不下提示框（最寬 300 px）：改放在上方或下方，左右不超出圖
    return { n, style: { left: Math.max(0, Math.min(n.x - 150, W.value - 300)) + 'px', ...(n.y > H / 2 ? { bottom: H - n.y + n.r + 8 + 'px' } : { top: n.y + n.r + 8 + 'px' }) } }
  }
  const right = n.x > W.value - 330
  return { n, style: { left: right ? 'auto' : n.x + n.r + 10 + 'px', right: right ? W.value - n.x + n.r + 10 + 'px' : 'auto', top: Math.min(n.y - 14, H - 96) + 'px' } }
})
</script>
<template>
  <figure class="tmap" data-testid="time-axis">
    <div class="wrap">
      <svg ref="el" :height="H" role="img" :aria-label="`時間圖：前人研究 ${before.length} 篇、後續研究 ${after.length} 篇`">
        <g v-for="v in yt" :key="'y' + v"><line :x1="L" :x2="W - R" :y1="y(v)" :y2="y(v)" class="grid" /><text :x="L - 8" :y="y(v) + 4" text-anchor="end" class="tk">{{ v.toFixed(2) }}</text></g>
        <line :x1="L" :x2="W - R" :y1="H - B" :y2="H - B" class="ax" />
        <g v-for="t in ticks" :key="t.yr"><line :x1="t.x" :x2="t.x" :y1="H - B" :y2="H - B + 4" class="ax" /><text :x="t.x" :y="H - B + 17" text-anchor="middle" class="tk">{{ t.yr }}</text></g>
        <text :x="4" :y="14" class="tk">相似度</text>
        <line :x1="sx" :x2="sx" :y1="T" :y2="H - B" class="seedline" />
        <path v-for="e in edges" :key="'e' + e.row" :d="e.d" class="edge" :class="[e.side, { hot: hot === e.row || sel === e.row, off: hot != null && hot !== e.row }]" />
        <g v-for="n in nodes" :key="n.row" class="pt" :class="[n.side, { hot: hot === n.row, sel: sel === n.row, ev: n.ev }]" tabindex="0" role="button"
           :aria-label="`${n.title}，${n.v1}，相似度 ${n.similarity.toFixed(2)}${n.ev ? '，有引用證據' : ''}`"
           @mouseenter="emit('hover', n.row)" @mouseleave="emit('hover', null)" @focus="emit('hover', n.row)" @blur="emit('hover', null)"
           @click="emit('pick', n.row)" @keydown.enter="emit('pick', n.row)" @keydown.space.prevent="emit('pick', n.row)">
          <circle :cx="n.x" :cy="n.y" :r="Math.max(13, n.r + 4)" class="hit" />
          <circle :cx="n.x" :cy="n.y" :r="n.r" class="dot" />
          <text v-if="n.lab" :x="n.lab.x" :y="n.lab.y" :text-anchor="n.lab.anchor" class="lab">{{ n.name }}</text>
        </g>
        <circle :cx="sx" :cy="T" r="8" class="seed" />
        <text :x="sx" :y="14" text-anchor="middle" class="seedlab">種子 {{ String(seed.v1 || '').slice(0, 4) }}</text>
      </svg>
      <div v-if="tip" class="tip" :style="tip.style" aria-hidden="true">
        <div class="serif">{{ tip.n.title }}</div>
        <div class="mute small">{{ authorsShort(tip.n.authors, 2) }}・{{ tip.n.v1 }}<br />相似度 {{ tip.n.similarity.toFixed(2) }}<template v-if="tip.n.importance?.cited_by_count != null">・被引 {{ num(tip.n.importance.cited_by_count) }} 次</template></div>
      </div>
    </div>
    <figcaption class="mute small">
      <span><i class="k before"></i>前人研究</span><span><i class="k after"></i>後續研究</span>
      <span><svg width="22" height="10" aria-hidden="true"><path d="M1 8C8 8 12 2 21 2" class="edge key" /></svg>有引用證據</span><span><i class="k open"></i>無引用證據</span>
      <span>圓點越大，被引次數越多</span>
    </figcaption>
  </figure>
</template>
<style scoped>
.tmap { margin:0 }
.wrap { position:relative }
.wrap > svg { width:100%; display:block; overflow:visible }
figcaption { display:flex; flex-wrap:wrap; gap:2px 18px; margin-top:6px }
figcaption svg { vertical-align:-1px; margin-right:5px }
.k { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:5px; vertical-align:-1px }
.k.before { background:var(--past) } .k.after { background:var(--next) } .k.open { border:2px solid var(--mute) }
.ax { stroke:var(--axis) } .grid { stroke:var(--grid) }
.tk { font-size:12px; fill:var(--mute); font-variant-numeric:tabular-nums }
.seedline { stroke:var(--ink); stroke-width:1; stroke-dasharray:3 4; opacity:.45 }
.seed { fill:var(--ink); stroke:var(--surface); stroke-width:2 }
.seedlab { font-size:12.5px; font-weight:700; fill:var(--ink) }
.edge { fill:none; stroke-width:1.4; opacity:.5; transition:opacity .12s }
.edge.before { stroke:var(--past) } .edge.after { stroke:var(--next) } .edge.key { stroke:var(--mute); opacity:1 }
.edge.off { opacity:.18 } .edge.hot { opacity:1; stroke-width:2.4 }
.hit { fill:transparent }
.pt { cursor:pointer; outline:none }
.dot { fill:var(--surface); stroke-width:2 }
.before .dot { stroke:var(--past) } .after .dot { stroke:var(--next) }
.before.ev .dot { fill:var(--past); stroke:var(--surface) } .after.ev .dot { fill:var(--next); stroke:var(--surface) }
.pt.hot .dot, .pt.sel .dot, .pt:focus-visible .dot { stroke:var(--ink); stroke-width:2.5 }
.lab { font-size:12px; fill:var(--ink-2); paint-order:stroke; stroke:var(--surface); stroke-width:3px; stroke-linejoin:round }
.pt.hot .lab, .pt.sel .lab { fill:var(--ink); font-weight:700 }
.tip { position:absolute; z-index:5; width:max-content; max-width:300px; pointer-events:none; background:var(--surface); border:1px solid var(--line-strong); border-radius:var(--radius-sm); box-shadow:var(--shadow-lg); padding:8px 11px; font-size:14px; line-height:1.4 }
.tip .small { margin-top:3px }
</style>
