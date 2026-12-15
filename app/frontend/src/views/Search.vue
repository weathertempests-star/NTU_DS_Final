<script setup>
// 文字搜尋：模糊標題比對（拼錯容錯、前綴補全）＋ 類別／年份 filter 下的向量搜尋（filtered ANN），兩者融合排序。
// 條件放在網址（/search?q=&cat=&from=&to=），可分享、可返回。
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, searchErrorText } from '../api.js'
import { nameOf } from '../lib/categories.js'
import { authorsShort } from '../lib/format.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'

const route = useRoute()
const router = useRouter()
const YEARS = { min: 1986, max: 2022 }

const text = ref(String(route.query.q || ''))
const cat = ref(String(route.query.cat || ''))
const from = ref(route.query.from ? Number(route.query.from) : null)
const to = ref(route.query.to ? Number(route.query.to) : null)
const cats = ref([])
const data = ref(null)
const state = ref('idle') // idle | loading | ready | error | noindex
const errMsg = ref('')
let token = 0
let timer = null

onMounted(async () => {
  try { cats.value = await api.categories('') } catch (e) { cats.value = [] }
})

const catValid = computed(() => !cat.value || cats.value.some((c) => c.label === cat.value) || !cats.value.length)
const yearsValid = computed(() => !(from.value && to.value && from.value > to.value))

async function run() {
  const q = text.value.trim()
  const query = { ...(q ? { q } : {}), ...(cat.value ? { cat: cat.value } : {}), ...(from.value ? { from: from.value } : {}), ...(to.value ? { to: to.value } : {}) }
  if (JSON.stringify(query) !== JSON.stringify(route.query)) router.replace({ path: '/search', query })
  if (!q) { data.value = null; state.value = 'idle'; return }
  if (!catValid.value || !yearsValid.value) return
  const my = ++token
  state.value = 'loading'
  try {
    const r = await api.search(q, { category: cat.value || null, year_from: from.value || null, year_to: to.value || null, k: 30 })
    if (my !== token) return
    data.value = r
    state.value = 'ready'
  } catch (e) {
    if (my !== token) return
    if (e.status === 503 && e.detail === 'search_index_missing') state.value = 'noindex'
    else { state.value = 'error'; errMsg.value = searchErrorText(e) }
  }
}
function soon() { clearTimeout(timer); timer = setTimeout(run, 300) }
watch([cat, from, to], run)
onMounted(() => { if (text.value.trim()) run() })

const corrections = computed(() => data.value?.query?.corrections ?? [])
const completions = computed(() => (data.value?.query?.terms ?? []).filter((t) => t.prefix && t.variants.length))
function why(p) {
  const out = []
  if (p.lexical_rank) out.push(`標題詞比對第 ${p.lexical_rank} 名`)
  if (p.vector_rank) out.push(`向量相似第 ${p.vector_rank} 名`)
  if (p.exact_title) out.unshift('標題完全相符')
  return out.join('・')
}
function clearFilters() { cat.value = ''; from.value = null; to.value = null }
</script>
<template>
  <section class="stack" style="padding-top:28px">
    <h1 style="font-size:30px;margin:0">搜尋論文</h1>
    <p class="mute" style="margin:0">輸入標題裡的詞，拼錯或沒打完也可以；可再限定類別與年份。結果融合「標題詞比對」與「向量相似度」兩份清單，並參考被引數。</p>

    <form class="sform card" @submit.prevent="run" role="search">
      <input class="input big" type="text" v-model="text" data-testid="search-input" autofocus
             placeholder="例如：atention is all you need、graph neural netw、dark mater halo"
             aria-label="搜尋論文標題" @input="soon" />
      <div class="filters">
        <label>類別
          <input class="input" list="cat-options" v-model.trim="cat" placeholder="不限" data-testid="search-cat" :class="{ bad: !catValid }" />
          <datalist id="cat-options"><option v-for="c in cats" :key="c.label" :value="c.label">{{ nameOf(c.label) }}</option></datalist>
        </label>
        <label>從
          <input class="input yr" type="number" :min="YEARS.min" :max="YEARS.max" v-model.number="from" placeholder="不限" data-testid="search-from" />
        </label>
        <label>到
          <input class="input yr" type="number" :min="YEARS.min" :max="YEARS.max" v-model.number="to" placeholder="不限" data-testid="search-to" :class="{ bad: !yearsValid }" />
        </label>
        <button v-if="cat || from || to" class="btn quiet sm" type="button" @click="clearFilters">清除條件</button>
        <button class="btn" type="submit">搜尋</button>
      </div>
      <div v-if="!catValid" class="mute small bad-text">沒有「{{ cat }}」這個類別。</div>
      <div v-if="!yearsValid" class="mute small bad-text">起始年份要早於結束年份。</div>
    </form>

    <div v-if="state === 'noindex'" class="card state" data-testid="search-noindex">
      <b>搜尋索引尚未建立</b>請在後端執行 <code>python -m app.backend.scripts.build_title_index</code>（全量約 1 分鐘）。
    </div>
    <div v-else-if="state === 'error'" class="card state"><b>搜尋失敗</b>{{ errMsg }}<div style="margin-top:10px"><button class="btn" @click="run">重試</button></div></div>
    <div v-else-if="state === 'loading' && !data" class="stack"><div v-for="i in 5" :key="i" class="sk" style="height:76px"></div></div>

    <template v-if="data && state !== 'noindex'">
      <div class="stack" style="gap:6px" :style="{ opacity: state === 'loading' ? 0.55 : 1 }">
        <div v-if="corrections.length" class="fix" data-testid="search-corrections">
          已自動更正：<span v-for="(c, i) in corrections" :key="i"><s>{{ c.from }}</s> → <b>{{ c.to }}</b><span v-if="i < corrections.length - 1">、</span></span>
        </div>
        <div v-if="completions.length" class="mute small">
          補全：<span v-for="(t, i) in completions" :key="i">{{ t.token }} → {{ t.variants.slice(0, 3).map((v) => v.word).join('／') }}<span v-if="i < completions.length - 1">；</span></span>
        </div>
        <QueryInspector :query="data.query" purpose="search" :context="{ shown: data.results.length }" />
      </div>
      <div v-if="!data.results.length" class="card state" data-testid="search-empty"><b>沒有結果</b>換個說法，或放寬類別與年份條件。</div>
      <div class="stack" style="gap:10px">
        <article v-for="(p, i) in data.results" :key="p.row" class="paper" data-testid="search-result" :data-row="p.row">
          <div class="row" style="align-items:flex-start;gap:12px">
            <span class="rank">{{ i + 1 }}</span>
            <div style="min-width:0;flex:1">
              <router-link :to="`/vertical/${p.row}`" class="paper-title" title="以這篇為種子，查前後研究">{{ p.title }}</router-link>
              <div class="paper-meta">{{ authorsShort(p.authors) }}・{{ p.v1 }}</div>
              <div class="paper-foot">
                <span v-for="l in p.labels.slice(0, 3)" :key="l" class="chip sm" :title="nameOf(l)">{{ l }}</span>
                <ImportanceBadge :importance="p.importance" />
                <span class="mute small">{{ why(p) }}<template v-if="p.similarity != null">・相似度 {{ p.similarity.toFixed(2) }}</template></span>
              </div>
            </div>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>
<style scoped>
.sform { display:flex; flex-direction:column; gap:12px; padding:16px }
.input.big { font-size:17px; padding:14px 16px }
.filters { display:flex; flex-wrap:wrap; gap:12px; align-items:flex-end }
.filters label { display:flex; flex-direction:column; gap:4px; font-size:12.5px; color:var(--mute) }
.filters .input { min-width:150px }
.filters .input.yr { min-width:0; width:96px }
.filters .btn:last-child { margin-left:auto }
.input.bad { border-color:var(--danger, #c0392b) }
.bad-text { color:var(--danger, #c0392b) }
.fix { font-size:14px; color:var(--ink-2) }
.fix s { color:var(--mute) }
.chip.sm { font-size:11.5px; padding:0 7px; line-height:20px; font-family:var(--mono) }
</style>
