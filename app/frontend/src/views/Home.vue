<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api.js'
import { nameOf, groupOf, FEATURED } from '../lib/categories.js'
import { num } from '../lib/format.js'
import { isLlmOff, AI } from '../lib/llm.js'

const router = useRouter()
const q = ref('')
const all = ref(null) // 全部類別，載入一次後在前端過濾
const loadError = ref(false)
const llmOk = ref(true)
const nlState = ref('idle') // idle | loading | error（暫時失敗，可重試）| unsupported
const active = ref(0)
const showAll = ref(false)

async function load() {
  loadError.value = false
  try { all.value = await api.categories('') } catch (e) { loadError.value = true }
}
onMounted(load)

const countOf = computed(() => Object.fromEntries((all.value ?? []).map((c) => [c.label, c.count])))
const term = computed(() => q.value.trim().toLowerCase())
const matches = computed(() => {
  if (!all.value || !term.value) return []
  return all.value.filter((c) => c.label.toLowerCase().includes(term.value) || nameOf(c.label).toLowerCase().includes(term.value)).slice(0, 8)
})
// 輸入的內容不像類別代碼時（有空白或中文句子），主動提供 AI 解析
const looksLikeSentence = computed(() => term.value.length >= 4 && (/\s/.test(q.value.trim()) || /[一-鿿]{3,}/.test(q.value)))
const featured = computed(() => FEATURED.filter((f) => !all.value || countOf.value[f.label]))
const popular = computed(() => (all.value ?? []).slice(0, 12))
const grouped = computed(() => {
  const g = {}
  for (const c of all.value ?? []) (g[groupOf(c.label)] ??= []).push(c)
  return Object.entries(g).sort((a, b) => b[1].length - a[1].length)
})

function go(label) { router.push(`/timeline/category/${label}`) }
function onEnter() {
  if (matches.value.length) go(matches.value[Math.min(active.value, matches.value.length - 1)].label)
  else if (llmOk.value && term.value) parse()
}
function move(d) { if (matches.value.length) active.value = (active.value + d + matches.value.length) % matches.value.length }
async function parse() {
  nlState.value = 'loading'
  try {
    const r = await api.parseQuery(q.value.trim())
    if (r.entity_type === 'category' && r.entity_id) {
      const query = {}
      if (r.year_from) query.from = r.year_from
      if (r.year_to) query.to = r.year_to
      router.push({ path: `/timeline/category/${r.entity_id}`, query })
    } else nlState.value = 'unsupported'
  } catch (e) {
    // 只有 llm_unavailable（離線且沒有快取、沒有 key）才隱藏；限流、連線失敗等暫時錯誤保留按鈕讓使用者重試
    if (isLlmOff(e)) { llmOk.value = false; nlState.value = 'idle' } else nlState.value = 'error'
  }
}
</script>
<template>
  <section class="hero">
    <div class="eyebrow">arXiv・2,138,591 篇・1986–2022</div>
    <h1>看類別的研究轉向，查論文的前後研究</h1>

    <div class="search" role="search">
      <svg class="search-ico" width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M12.5 12.5L16 16"/></svg>
      <input class="input" type="text" v-model="q" data-testid="cat-input" autofocus
             placeholder="類別代碼或名稱（cs.CL、電腦視覺），或一句描述"
             aria-label="搜尋類別" @input="active = 0; nlState = 'idle'" @keydown.enter="onEnter" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" />
      <div v-if="term" class="suggest card" data-testid="suggest">
        <ul v-if="matches.length" data-testid="cat-list">
          <li v-for="(c, i) in matches" :key="c.label">
            <router-link :to="`/timeline/category/${c.label}`" class="sug" :class="{ on: i === active }" @mouseenter="active = i">
              <span><b>{{ c.label }}</b><span class="mute">　{{ nameOf(c.label) }}</span></span>
              <span class="mute num">{{ num(c.count) }} 篇</span>
            </router-link>
          </li>
        </ul>
        <div v-else-if="all" class="mute" style="padding:10px 12px">沒有符合「{{ q.trim() }}」的類別。</div>
        <div v-if="llmOk && (looksLikeSentence || !matches.length)" class="nl" data-testid="nl-box">
          <button class="btn ai" type="button" :disabled="nlState === 'loading'" @click="parse" data-testid="nl-go">
            <span v-if="nlState === 'loading'">解析中<span class="dots"></span></span>
            <span v-else-if="nlState === 'error'">重試</span>
            <span v-else>AI 解析「{{ q.trim().length > 24 ? q.trim().slice(0, 24) + '…' : q.trim() }}」</span>
          </button>
          <span v-if="nlState === 'error'" class="mute" data-testid="nl-retry">{{ AI.failed }}，請重試或直接選類別。</span>
          <span v-if="nlState === 'unsupported'" class="mute">只能解析到類別，請直接選類別。</span>
        </div>
        <div v-if="!llmOk" class="mute" style="padding:10px 12px" data-testid="nl-off">AI 解析無法使用（離線且無快取），請直接選類別。</div>
      </div>
    </div>
    <div class="row small mute" style="margin-top:10px">
      <span>範例：</span>
      <button v-for="s in ['cs.CL', '電腦視覺', '2018 到 2022 年自然語言處理的轉變']" :key="s" class="chip" type="button" @click="q = s; active = 0">{{ s }}</button>
    </div>
  </section>

  <section class="steps">
    <div v-for="(s, i) in [
      ['時間軸', '每年論文數，以及相對前一年的轉向程度。'],
      ['代表論文', '每年最接近主題重心的論文，依被引排名排序。'],
      ['前後研究', '以論文為種子，查更早與更晚的相似論文及引用證據。'],
    ]" :key="i" class="step">
      <span class="rank">{{ i + 1 }}</span>
      <div><b>{{ s[0] }}</b><div class="mute">{{ s[1] }}</div></div>
    </div>
  </section>

  <section class="stack">
    <div class="spread"><h2>建議起點</h2></div>
    <div class="grid4">
      <router-link v-for="f in featured" :key="f.label" :to="{ path: `/timeline/category/${f.label}`, query: f.year ? { year: f.year } : {} }" class="card start" :data-testid="`start-${f.label}`">
        <b class="start-code">{{ f.label }}</b>
        <div class="start-name">{{ nameOf(f.label) }}</div>
        <div class="mute">{{ f.hint }}</div>
        <div class="mute num small" style="margin-top:8px">{{ countOf[f.label] ? num(countOf[f.label]) + ' 篇' : '' }}</div>
      </router-link>
    </div>
  </section>

  <section class="stack" style="margin-top:36px">
    <div class="spread">
      <h2>{{ showAll ? '全部類別' : '論文最多的類別' }}</h2>
      <button v-if="all" class="btn quiet sm" type="button" @click="showAll = !showAll" data-testid="toggle-all">{{ showAll ? '收合' : `全部 ${all.length} 個` }}</button>
    </div>
    <div v-if="loadError" class="card state"><b>類別清單載入失敗</b>請確認後端已啟動。<div style="margin-top:10px"><button class="btn" @click="load">重試</button></div></div>
    <div v-else-if="!all" class="grid6"><div v-for="i in 12" :key="i" class="sk" style="height:58px"></div></div>
    <div v-else-if="!showAll" class="grid6">
      <router-link v-for="c in popular" :key="c.label" :to="`/timeline/category/${c.label}`" class="cat">
        <b>{{ c.label }}</b><span class="mute small">{{ nameOf(c.label) || groupOf(c.label) }}</span><span class="mute small num">{{ num(c.count) }}</span>
      </router-link>
    </div>
    <div v-else class="stack">
      <div v-for="[g, list] in grouped" :key="g">
        <div class="eyebrow" style="margin-bottom:8px">{{ g }}・{{ list.length }}</div>
        <div class="grid6">
          <router-link v-for="c in list" :key="c.label" :to="`/timeline/category/${c.label}`" class="cat">
            <b>{{ c.label }}</b><span class="mute small">{{ nameOf(c.label) }}</span><span class="mute small num">{{ num(c.count) }}</span>
          </router-link>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.hero { padding:36px 0 8px; max-width:820px }
.hero .eyebrow { text-transform:none } /* 保留 arXiv 的大小寫 */
.hero h1 { font-size:40px; margin:10px 0 12px }
.search { position:relative; margin-top:24px }
.search .input { padding:16px 16px 16px 46px; font-size:17px; border-radius:14px; box-shadow:var(--shadow) }
.search-ico { position:absolute; left:16px; top:19px; color:var(--mute) }
.suggest { position:absolute; left:0; right:0; top:calc(100% + 6px); z-index:20; padding:6px; box-shadow:var(--shadow-lg) }
.suggest ul { list-style:none; margin:0; padding:0 }
.sug { display:flex; justify-content:space-between; gap:12px; padding:9px 12px; border-radius:8px; color:var(--ink) }
.sug:hover { text-decoration:none }
.sug.on { background:var(--accent-soft) }
.nl { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:8px 8px 4px; border-top:1px solid var(--line); margin-top:6px }
.suggest ul + .nl { margin-top:6px }
.steps { display:grid; grid-template-columns:repeat(3,1fr); gap:16px; margin:36px 0 }
.step { display:flex; gap:12px; align-items:flex-start }
.grid4 { display:grid; grid-template-columns:repeat(auto-fill,minmax(250px,1fr)); gap:14px }
.grid6 { display:grid; grid-template-columns:repeat(auto-fill,minmax(180px,1fr)); gap:10px }
.start { display:block; color:var(--ink); transition:transform .12s,border-color .12s }
.start:hover { text-decoration:none; border-color:var(--accent); transform:translateY(-2px) }
.start-code { font-family:var(--mono); font-size:15px; color:var(--accent) }
.start-name { font-size:18px; font-weight:700; margin:6px 0 2px }
.cat { display:grid; grid-template-columns:1fr auto; gap:0 8px; padding:9px 12px; border:1px solid var(--line); border-radius:10px; background:var(--surface); color:var(--ink) }
.cat b { font-family:var(--mono); font-size:13.5px }
.cat span:nth-child(2) { grid-column:1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
.cat span:nth-child(3) { grid-row:1; grid-column:2 }
.cat:hover { text-decoration:none; border-color:var(--accent) }
@media (max-width:800px) { .steps { grid-template-columns:1fr } .hero h1 { font-size:30px } }
</style>
