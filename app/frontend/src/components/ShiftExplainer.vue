<script setup>
// 「轉向程度怎麼算」說明卡：示意圖 + 四步驟 + 三級門檻 + 限制（倍數受篇數影響）
import { num } from '../lib/format.js'
defineProps({ nPerm: { type: Number, default: 1000 } })
const emit = defineEmits(['close'])
// 示意圖的兩群點（固定座標，不是真實資料）
const A = [[60, 60], [72, 50], [88, 58], [66, 78], [82, 74], [95, 86], [56, 92], [76, 96], [94, 66], [70, 66]]
const B = [[166, 40], [180, 32], [196, 44], [172, 58], [188, 60], [206, 50], [160, 62], [184, 46], [200, 70], [176, 72]]
const mean = (ps) => [ps.reduce((s, p) => s + p[0], 0) / ps.length, ps.reduce((s, p) => s + p[1], 0) / ps.length]
const ca = mean(A), cb = mean(B)
</script>
<template>
  <div class="explainer" data-testid="shift-explainer" role="region" aria-label="轉向程度怎麼算">
    <div class="spread">
      <h3>轉向程度怎麼算</h3>
      <button class="icon-btn x" type="button" aria-label="關閉說明" @click="emit('close')">×</button>
    </div>
    <div class="ex-body">
      <svg viewBox="0 0 260 124" class="ex-fig" role="img" aria-label="示意圖：去年與今年的論文各成一群點，各有一個重心，兩個重心之間的距離就是差距">
        <circle v-for="(p, i) in A" :key="'a' + i" :cx="p[0]" :cy="p[1]" r="4" class="pa" />
        <circle v-for="(p, i) in B" :key="'b' + i" :cx="p[0]" :cy="p[1]" r="4" class="pb" />
        <line :x1="ca[0]" :y1="ca[1]" :x2="cb[0]" :y2="cb[1]" class="gap" />
        <text :x="(ca[0] + cb[0]) / 2" :y="(ca[1] + cb[1]) / 2 - 8" text-anchor="middle" class="lab">差距</text>
        <g v-for="(c, i) in [ca, cb]" :key="'c' + i">
          <circle :cx="c[0]" :cy="c[1]" r="7" class="ctr" />
          <path :d="`M${c[0] - 3.5} ${c[1]}h7M${c[0]} ${c[1] - 3.5}v7`" class="ctr-x" />
        </g>
        <text x="76" y="118" text-anchor="middle" class="lab a">去年的論文</text>
        <text x="184" y="94" text-anchor="middle" class="lab b">今年的論文</text>
      </svg>
      <ol class="steps">
        <li>把兩年的論文標題各轉成向量，各取平均，叫做「主題重心」（⊕）。</li>
        <li>量兩個重心差多遠。</li>
        <li>把兩年的論文混在一起、隨機分成兩堆，重複 {{ num(nPerm) }} 次，看純屬巧合時通常差多遠。</li>
        <li>實際差距 ÷ 巧合差距 = 倍數。1 倍代表和巧合一樣。</li>
      </ol>
    </div>
    <table class="data levels">
      <thead><tr><th>程度</th><th>條件</th></tr></thead>
      <tbody>
        <tr><td><i class="sw major"></i>明顯轉向 <span class="tri">▲</span></td><td>倍數 ≥ 3 且 p ≤ 0.01</td></tr>
        <tr><td><i class="sw moderate"></i>有變化</td><td>倍數 ≥ 1.5 且 p ≤ 0.05</td></tr>
        <tr><td><i class="sw stable"></i>平穩</td><td>其他</td></tr>
      </tbody>
    </table>
    <p class="mute small">p 值：隨機分組裡，差距不小於實際差距的比例。越小越不像巧合。</p>
    <p class="limit"><b>限制：</b>論文越多的年份，越容易得到大倍數，所以不同年份的倍數不能直接比大小。</p>
    <p class="mute small">↓／↑ 的詞：比較兩年的標題用詞，列出前一年（↓）與當年（↑）相對較常出現的詞。是統計訊號，可能有雜訊。</p>
  </div>
</template>
<style scoped>
.explainer { margin-top:12px; border:1px solid var(--line-strong); border-radius:10px; padding:14px 16px; background:var(--surface-2) }
.x { width:28px; height:28px; font-size:16px }
.ex-body { display:flex; gap:18px; align-items:center; flex-wrap:wrap; margin-top:6px }
.ex-fig { width:240px; flex:none; height:auto }
.pa { fill:var(--series-count); opacity:.55 }
.pb { fill:var(--series-shift); opacity:.55 }
.ctr { fill:var(--surface); stroke:var(--ink); stroke-width:2 }
.ctr-x { stroke:var(--ink); stroke-width:1.6 }
.gap { stroke:var(--ink); stroke-width:1.5; stroke-dasharray:4 3 }
.lab { font-size:11px; font-weight:700; fill:var(--ink-2) }
.lab.a { fill:var(--series-count) }
.lab.b { fill:var(--series-shift) }
.steps { margin:0; padding-left:20px; flex:1; min-width:240px; font-size:14px; line-height:1.7 }
.levels { margin-top:10px; max-width:420px }
.levels td:first-child { white-space:nowrap }
.sw { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:-1px; background:var(--series-shift) }
.sw.moderate { opacity:.6 }
.sw.stable { opacity:.3 }
.tri { color:var(--series-shift); font-size:11px }
.limit { margin:10px 0 6px; padding:8px 10px; border-radius:8px; background:var(--ai-soft); border:1px solid var(--ai-line); font-size:13.5px; color:var(--ink) }
</style>
