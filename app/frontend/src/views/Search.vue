<script setup>
// 文字搜尋：模糊標題比對（拼錯容錯、前綴補全）＋ 類別／年份 filter 下的向量搜尋（filtered ANN），兩者融合排序。
// 條件放在網址（/search?q=&cat=&from=&to=），可分享、可返回。
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, searchErrorText } from '../api.js'
import { nameOf } from '../lib/categories.js'
import { authorsShort } from '../lib/format.js'
import { YEAR_RANGES } from '../lib/query.js'
import { searchKey, searchLabel, paperItem } from '../lib/library.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'
import SaveButton from '../components/SaveButton.vue'

const route = useRoute()
const router = useRouter()
const YEARS = { min: 1986, max: 2022 }

// 不需要 LLM 的範例：拼錯、加類別、加年份
const EXAMPLES = [{ q: 'atention is all you need' }, { q: 'word representations', cat: 'cs.CL' }, { q: 'graph neural network', from: 2019, to: 2022 }]

const text = ref('')
const cat = ref('')
const from = ref(null)
const to = ref(null)
function read(v) { text.value = String(v.q || ''); cat.value = String(v.cat || ''); from.value = Number(v.from) || null; to.value = Number(v.to) || null }
read(route.query)
const cats = ref([])
const data = ref(null)
const ran = ref(null) // 目前結果對應的搜尋條件，收藏用
const state = ref('idle') // idle | loading | ready | error | noindex
const errMsg = ref('')
let token = 0
let timer = null

onMounted(async () => {
  try { cats.value = await api.categories('') } catch (e) { cats.value = [] }
})

const catValid = computed(() => !cat.value || cats.value.some((c) => c.label === cat.value) || !cats.value.length)
const catTyping = ref(false) // 還在輸入、而且可能打到一半時，先不說沒有這個類別
const catBad = computed(() => !catValid.value && !(catTyping.value && cats.value.some((c) => c.label.toLowerCase().startsWith(cat.value.toLowerCase()))))
const yearsValid = computed(() => !(from.value && to.value && from.value > to.value))

const toQuery = () => Object.fromEntries(Object.entries({ q: text.value.trim(), cat: cat.value, from: from.value, to: to.value }).filter(([, v]) => v).map(([k, v]) => [k, String(v)]))
let written = null // 這一頁自己寫進網址的條件
async function run() {
  clearTimeout(timer)
  const my = ++token // 前一次還沒回來的結果作廢
  const q = text.value.trim(), query = toQuery()
  written = JSON.stringify(query)
  if (written !== JSON.stringify(route.query)) router.replace({ path: '/search', query })
  if (!q) { data.value = null; state.value = 'idle'; return }
  if (!catValid.value || !yearsValid.value) return
  state.value = 'loading'
  try {
    const r = await api.search(q, { category: cat.value || null, year_from: from.value || null, year_to: to.value || null, k: 30 })
    if (my !== token) return
    data.value = r
    const s = { q, cat: cat.value || null, from: from.value || null, to: to.value || null }
    ran.value = { kind: 'search', key: searchKey(s), label: searchLabel(s) }
    state.value = 'ready'
  } catch (e) {
    if (my !== token) return
    if (e.status === 503 && e.detail === 'search_index_missing') state.value = 'noindex'
    else { state.value = 'error'; errMsg.value = searchErrorText(e) }
  }
}
function soon() { clearTimeout(timer); timer = setTimeout(run, 300) }
onUnmounted(() => { clearTimeout(timer); token++ }) // 剛打完字就離開時，不要再把網址改回搜尋頁
watch(cat, (v) => { const c = cats.value.find((x) => x.label.toLowerCase() === v.toLowerCase()); if (c) cat.value = c.label }) // 不分大小寫
watch([cat, from, to], () => { if (JSON.stringify(toQuery()) !== written) run() })
// 網址不是這一頁改的（點範例、頂列的「搜尋論文」、上一頁）：依網址重新搜尋
watch(() => route.query, (v) => { if (route.path === '/search' && JSON.stringify(v) !== written) { read(v); run() } })
onMounted(() => { if (text.value.trim()) run() })
const zh = computed(() => /[一-鿿]{2,}/.test(ran.value?.label ?? ''))

const corrections = computed(() => data.value?.query?.corrections ?? [])
const completions = computed(() => (data.value?.query?.terms ?? []).filter((t) => t.prefix && t.variants.length))
function why(p) {
  const out = []
  if (p.lexical_rank) out.push(`標題詞比對第 ${p.lexical_rank} 名`)
  if (p.vector_rank) out.push(`向量相似第 ${p.vector_rank} 名`)
  if (p.exact_title) out.unshift('標題完全相符')
  return out.join('・')
}
// 目前結果裡的類別與篇數，點一下就加成條件
const facet = computed(() => {
  const c = {}
  for (const p of data.value?.results ?? []) for (const l of p.labels) c[l] = (c[l] ?? 0) + 1
  return Object.entries(c).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 8)
})
const isRange = (r) => (from.value || null) === r[1] && (to.value || null) === r[2]
function setRange(r) { const on = isRange(r); from.value = on ? null : r[1]; to.value = on ? null : r[2] }
function clearFilters() { cat.value = ''; from.value = null; to.value = null }
</script>
<template>
  <div class="spage">
    <form class="top" @submit.prevent="run" role="search">
      <h1>搜尋論文</h1>
      <div class="bar">
        <input class="input" type="text" v-model="text" data-testid="search-input" autofocus spellcheck="false"
               placeholder="標題裡的詞，拼錯或沒打完也可以，例如 atention is all you need" aria-label="搜尋論文標題" @input="soon" />
        <button class="btn" type="submit">搜尋</button>
      </div>
    </form>

    <aside class="facets" aria-label="篩選條件">
      <div class="spread"><h2>篩選條件</h2><button v-if="cat || from || to" class="link-btn small" type="button" @click="clearFilters">清除條件</button></div>
      <div class="fgrp">
        <label class="label" for="f-cat">類別</label>
        <input id="f-cat" class="input" list="cat-options" v-model.trim="cat" placeholder="不限" data-testid="search-cat" :class="{ bad: catBad }" :aria-invalid="catBad" aria-describedby="cat-err" @focus="catTyping = true" @blur="catTyping = false" />
        <datalist id="cat-options"><option v-for="c in cats" :key="c.label" :value="c.label">{{ nameOf(c.label) }}</option></datalist>
        <div v-if="catBad" id="cat-err" class="small bad-text" role="alert">沒有「{{ cat }}」這個類別。</div>
        <ul v-if="facet.length" class="flist" aria-label="目前結果中的類別">
          <li v-for="[l, n] in facet" :key="l"><button type="button" :aria-pressed="cat === l" @click="cat = cat === l ? '' : l"><span><code>{{ l }}</code> {{ nameOf(l) }}</span><span class="num mute">{{ n }}</span></button></li>
        </ul>
      </div>
      <div class="fgrp">
        <span class="label">首次上傳年份</span>
        <div class="yrs">
          <input class="input" type="number" :min="YEARS.min" :max="YEARS.max" v-model.number="from" placeholder="起" aria-label="起始年份" data-testid="search-from" />
          <span class="mute">–</span>
          <input class="input" type="number" :min="YEARS.min" :max="YEARS.max" v-model.number="to" placeholder="迄" aria-label="結束年份" data-testid="search-to" :class="{ bad: !yearsValid }" :aria-invalid="!yearsValid" aria-describedby="yr-err" />
        </div>
        <div v-if="!yearsValid" id="yr-err" class="small bad-text" role="alert">起始年份不能晚於結束年份。</div>
        <ul class="flist"><li v-for="r in YEAR_RANGES" :key="r[0]"><button type="button" :aria-pressed="isRange(r)" @click="setRange(r)">{{ r[0] }}</button></li></ul>
      </div>
    </aside>

    <section class="res">
      <div v-if="state === 'noindex'" class="panel state" data-testid="search-noindex">
        <b>搜尋索引尚未建立</b>請在後端執行 <code>python -m app.backend.scripts.build_title_index</code>（全量約 1 分鐘）。
      </div>
      <div v-else-if="state === 'error'" class="panel state"><b>搜尋失敗</b>{{ errMsg }}<div style="margin-top:10px"><button class="btn" @click="run">重試</button></div></div>
      <div v-else-if="state === 'loading' && !data" class="stack"><div v-for="i in 6" :key="i" class="sk" style="height:70px"></div></div>
      <div v-else-if="state === 'idle'" class="panel state"><b>輸入標題裡的詞開始搜尋</b>結果依標題詞比對與向量相似度排序，並參考被引數。
        <div class="row ex"><span class="small">範例</span><router-link v-for="s in EXAMPLES" :key="s.q" :to="{ path: '/search', query: s }" class="chip" data-testid="search-example">{{ searchLabel(s) }}</router-link></div>
      </div>

      <div v-if="data && state !== 'noindex' && state !== 'error' && state !== 'idle'" :style="{ opacity: state === 'loading' ? 0.55 : 1 }">
        <p v-if="zh" class="mute small zh">論文標題是英文，請改用英文搜尋，或在<router-link to="/">首頁</router-link>輸入中文描述，用「AI 解析」找類別與年份。</p>
        <div v-if="corrections.length" class="fix" data-testid="search-corrections">
          已自動更正：<span v-for="(c, i) in corrections" :key="i"><s>{{ c.from }}</s> → <b>{{ c.to }}</b><span v-if="i < corrections.length - 1">、</span></span>
        </div>
        <div v-if="completions.length" class="mute small">
          補全：<span v-for="(t, i) in completions" :key="i">{{ t.token }} → {{ t.variants.slice(0, 3).map((v) => v.word).join('／') }}<span v-if="i < completions.length - 1">；</span></span>
        </div>
        <div class="qrow"><QueryInspector :query="data.query" purpose="search" :context="{ shown: data.results.length }" /><SaveButton v-if="ran" :item="ran" what="搜尋條件" /></div>
        <div v-if="!data.results.length" class="panel state" data-testid="search-empty"><b>沒有結果</b>換個說法，或放寬類別與年份條件。</div>
        <div v-else class="list">
          <article v-for="(p, i) in data.results" :key="p.row" class="paper" data-testid="search-result" :data-row="p.row">
            <div class="paper-in">
              <span class="rank">{{ i + 1 }}</span>
              <div>
                <router-link :to="`/vertical/${p.row}`" class="paper-title" title="以這篇為種子，查前後研究">{{ p.title }}</router-link>
                <div class="paper-meta">{{ authorsShort(p.authors) }}・<span class="nb">{{ p.v1 }}</span></div>
                <div class="paper-foot">
                  <span v-for="l in p.labels.slice(0, 3)" :key="l" class="chip code" :title="nameOf(l)">{{ l }}</span>
                  <ImportanceBadge :importance="p.importance" />
                  <span>{{ why(p) }}<template v-if="p.similarity != null">・相似度 {{ p.similarity.toFixed(2) }}</template></span>
                </div>
              </div>
              <SaveButton :item="paperItem(p)" />
            </div>
          </article>
        </div>
      </div>
    </section>
  </div>
</template>
<style scoped>
.spage { display:grid; grid-template-columns:250px minmax(0,1fr); grid-template-areas:"top top" "facets res"; gap:22px 36px; align-items:start; padding-top:10px }
.top { grid-area:top } .facets { grid-area:facets; position:sticky; top:76px } .res { grid-area:res; min-width:0; max-width:960px }
.bar { display:flex; gap:10px; margin-top:10px; max-width:820px } .bar .input { font-size:16.5px; padding:11px 14px } .bar .btn { padding:0 20px }
.facets h2 { font-size:15px }
.fgrp { display:flex; flex-direction:column; gap:6px; padding:12px 0; border-top:1px solid var(--line); margin-top:10px }
.fgrp + .fgrp { margin-top:0 }
.yrs { display:flex; align-items:center; gap:8px }
.flist { list-style:none; margin:2px 0 0; padding:0 }
.flist button { display:flex; justify-content:space-between; gap:8px; width:100%; border:0; background:none; text-align:left; padding:4px 8px; margin:0 -8px; width:calc(100% + 16px); border-radius:var(--radius-sm); font-size:13.5px; color:var(--ink-2) }
.flist button > span:first-child { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.flist button:hover { background:var(--surface-2) }
.flist button[aria-pressed="true"] { background:var(--ink); color:var(--surface) } .flist button[aria-pressed="true"] .mute { color:inherit }
.ex { justify-content:center; gap:8px; margin-top:16px } .ex .chip { padding:3px 11px; font-size:13px }
.zh { margin:0 0 6px }
.fix { font-size:14px; color:var(--ink-2) }
.fix s { color:var(--mute) }
.qrow { display:flex; align-items:flex-start; gap:8px 16px; margin:4px 0 12px } .qrow .qi { flex:1; min-width:0 }
@media (max-width:860px) { .spage { grid-template-columns:minmax(0,1fr); grid-template-areas:"top" "facets" "res" } .facets { position:static } .flist { display:flex; flex-wrap:wrap; gap:4px } .flist button { width:auto; margin:0; border:1px solid var(--line) } .flist button > span:first-child { max-width:180px } }
@media (max-width:600px) { .qrow { flex-direction:column } }
</style>
