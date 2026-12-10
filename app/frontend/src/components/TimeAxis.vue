<script setup>
// 時間軸縮圖：種子在中間的直線，左邊是前人研究、右邊是後續發展。
// 橫軸是首次上傳時間，縱軸是與種子的相似度；實心點代表有引用證據。
import { computed } from 'vue'
const props = defineProps({ seed: Object, before: Array, after: Array, hot: [Number, String] })
const emit = defineEmits(['hover', 'pick'])
const W = 1000, H = 150, L = 46, R = 16, T = 14, B = 30
const pts = computed(() => [...props.before.map((r) => ({ ...r, side: 'before' })), ...props.after.map((r) => ({ ...r, side: 'after' }))])
const dom = computed(() => {
  const ts = [props.seed.v1_ts, ...pts.value.map((p) => p.v1_ts)]
  let lo = Math.min(...ts), hi = Math.max(...ts)
  const pad = Math.max((hi - lo) * 0.04, 86400 * 30)
  return [lo - pad, hi + pad]
})
const sims = computed(() => {
  const s = pts.value.map((p) => p.similarity)
  if (!s.length) return [0, 1]
  const lo = Math.min(...s), hi = Math.max(...s)
  const pad = Math.max((hi - lo) * 0.15, 0.02)
  return [lo - pad, hi + pad]
})
const x = (ts) => L + ((ts - dom.value[0]) / (dom.value[1] - dom.value[0])) * (W - L - R)
const y = (s) => T + (1 - (s - sims.value[0]) / (sims.value[1] - sims.value[0])) * (H - T - B)
const ticks = computed(() => {
  const y0 = new Date(dom.value[0] * 1000).getUTCFullYear() + 1, y1 = new Date(dom.value[1] * 1000).getUTCFullYear()
  const step = Math.max(1, Math.ceil((y1 - y0 + 1) / 12))
  const out = []
  for (let yr = y0; yr <= y1; yr += step) out.push({ yr, x: x(Date.UTC(yr, 0, 1) / 1000) })
  return out
})
const yt = computed(() => [sims.value[0] + (sims.value[1] - sims.value[0]) * 0.15, sims.value[1] - (sims.value[1] - sims.value[0]) * 0.15])
const hasEv = (p) => p.evidence && (p.evidence.cites_seed || p.evidence.cited_by_seed)
</script>
<template>
  <figure class="taxis" data-testid="time-axis">
    <svg :viewBox="`0 0 ${W} ${H}`" role="img" :aria-label="`時間軸：${before.length} 篇前人研究、${after.length} 篇後續發展`">
      <line :x1="L" :x2="W - R" :y1="H - B" :y2="H - B" class="ax" />
      <g v-for="t in ticks" :key="t.yr"><line :x1="t.x" :x2="t.x" :y1="H - B" :y2="H - B + 4" class="ax" /><text :x="t.x" :y="H - B + 17" text-anchor="middle" class="tk">{{ t.yr }}</text></g>
      <text v-for="v in yt" :key="v" :x="L - 8" :y="y(v) + 4" text-anchor="end" class="tk">{{ v.toFixed(2) }}</text>
      <text :x="L - 8" :y="T - 2" text-anchor="end" class="tk">相似度</text>
      <rect :x="L" :y="T" :width="Math.max(0, x(seed.v1_ts) - L)" :height="H - T - B" class="zone" />
      <line :x1="x(seed.v1_ts)" :x2="x(seed.v1_ts)" :y1="T - 4" :y2="H - B" class="seedline" />
      <text :x="x(seed.v1_ts)" :y="H - 2" text-anchor="middle" class="seedlab">種子</text>
      <g v-for="p in pts" :key="p.row" class="pt" :class="{ hot: hot === p.row, ev: hasEv(p) }" tabindex="0" role="button"
         :aria-label="`${p.title}，${p.v1}，相似度 ${p.similarity.toFixed(2)}`"
         @mouseenter="emit('hover', p.row)" @mouseleave="emit('hover', null)" @focus="emit('hover', p.row)" @blur="emit('hover', null)"
         @click="emit('pick', p.row)" @keydown.enter="emit('pick', p.row)">
        <circle :cx="x(p.v1_ts)" :cy="y(p.similarity)" r="14" class="hit" />
        <circle :cx="x(p.v1_ts)" :cy="y(p.similarity)" :r="hot === p.row ? 8 : 6" class="dot" />
        <title>{{ p.title }}（{{ p.v1 }}）</title>
      </g>
    </svg>
    <figcaption class="mute small row" style="gap:16px">
      <span><svg width="12" height="12"><circle cx="6" cy="6" r="5" class="lg ev" /></svg> 有引用證據</span>
      <span><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" class="lg" /></svg> 只有標題相似</span>
      <span>橫軸：首次上傳 arXiv 的時間；越高代表標題與種子越相似。點圓點可跳到該論文。</span>
    </figcaption>
  </figure>
</template>
<style scoped>
.taxis { margin:0 }
.taxis > svg { width:100%; height:auto; display:block; overflow:visible }
figcaption svg { vertical-align:-1px }
.ax { stroke:var(--axis); stroke-width:1 }
.tk { font-size:11px; fill:var(--mute); font-variant-numeric:tabular-nums }
.zone { fill:var(--surface-2) }
.seedline { stroke:var(--ink); stroke-width:2 }
.seedlab { font-size:11px; font-weight:700; fill:var(--ink) }
.hit { fill:transparent }
.dot { fill:var(--surface); stroke:var(--accent); stroke-width:2; transition:r .1s }
.pt { cursor:pointer; outline:none }
.pt.ev .dot { fill:var(--accent); stroke:var(--surface) }
.pt.hot .dot, .pt:focus-visible .dot { stroke:var(--ink); stroke-width:2.5 }
.lg { fill:var(--surface); stroke:var(--accent); stroke-width:2 }
.lg.ev { fill:var(--accent); stroke:var(--surface) }
</style>
