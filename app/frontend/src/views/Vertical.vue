<script setup>
import { ref, computed, onMounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { authorsShort, detex, gap, arxivUrl } from '../lib/format.js'
import { journey, remember, titleOf } from '../lib/journey.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'
import TimeAxis from '../components/TimeAxis.vue'
import CiteText from '../components/CiteText.vue'
import LineageMap from '../components/LineageMap.vue'
import { llmState, AI } from '../lib/llm.js'

const props = defineProps({ row: String })
const route = useRoute()
const router = useRouter()

const data = ref(null)
const state = ref('loading') // loading | ready | error
const refreshing = ref(false)
const scope = ref('all') // 'all' 或某個類別代碼
const onlyEvidence = ref(false)
const relOn = ref(false)
const rel = ref({}) // row -> { relation, reason }
const relState = ref('idle') // idle | loading | done | unavailable（離線且沒有快取）| error（暫時失敗，可重試）
const relMeta = ref(null)
const picked = ref([])
const draft = ref(null)
const draftState = ref('idle') // idle | loading | done | unavailable | error
const drawer = ref(false)
const copied = ref(false)
const hot = ref(null)
const flash = ref(null)
const absOpen = ref(false)
const enrichState = ref('idle') // idle | loading | done
const enrichFilled = ref(0)
let enrichToken = 0

const trail = computed(() => (route.query.trail ? String(route.query.trail).split(',').filter(Boolean) : []))
const REL = {
  method_precursor: { label: '方法前身', color: 'var(--rel-precursor)', hint: '種子的方法直接建立在它之上' },
  same_problem: { label: '同問題・不同方法', color: 'var(--rel-same)', hint: '處理同一個問題，但做法不同' },
  extension: { label: '延伸／應用', color: 'var(--rel-ext)', hint: '延伸或應用了種子的方法' },
  lexical_only: { label: '只是字面相似', color: 'var(--rel-lex)', hint: '標題用詞接近，但內容關聯不大' },
}
const RANK = { method_precursor: 0, extension: 1, same_problem: 2, lexical_only: 3 }
const COLS = [
  { key: 'before', title: '前人研究', sub: '比種子更早上傳的相關論文', empty: '找不到更早的相關論文。' },
  { key: 'after', title: '後續發展', sub: '比種子更晚上傳的相關論文', empty: '找不到更晚的相關論文。' },
]

const hasEv = (r) => !!(r.evidence && (r.evidence.cites_seed || r.evidence.cited_by_seed))
function view(key) {
  let list = data.value[key].results
  if (onlyEvidence.value) list = list.filter(hasEv)
  if (relOn.value && relState.value === 'done') list = [...list].sort((a, b) => (RANK[rel.value[a.row]?.relation] ?? 4) - (RANK[rel.value[b.row]?.relation] ?? 4))
  return list
}
const evCount = (key) => data.value[key].results.filter(hasEv).length
const relCounts = computed(() => {
  const c = {}
  for (const r of Object.values(rel.value)) c[r.relation] = (c[r.relation] ?? 0) + 1
  return c
})
const allResults = computed(() => (data.value ? [...data.value.before.results, ...data.value.after.results] : []))
const pickedPapers = computed(() => picked.value.map((r) => allResults.value.find((x) => x.row === r)).filter(Boolean))

async function load(keep = false) {
  if (keep) refreshing.value = true; else state.value = 'loading'
  try {
    const d = await api.vertical(Number(props.row), scope.value === 'all' ? 'all' : 'category', scope.value === 'all' ? null : scope.value)
    data.value = d
    remember(d.seed.row, d.seed.title)
    for (const r of [...d.before.results, ...d.after.results]) remember(r.row, r.title)
    if (!journey.category && d.seed.labels?.length) journey.category = d.seed.labels[0]
    rel.value = {}; relOn.value = false; relState.value = 'idle'; picked.value = picked.value.filter((r) => [...d.before.results, ...d.after.results].some((x) => x.row === r))
    state.value = 'ready'
    enrich()
  } catch (e) { if (!keep) state.value = 'error' }
  refreshing.value = false
}
// 補抓引用資料（契約 C3）：沒有 OpenAlex 紀錄的列（種子沒有時全部重算證據）即時查，
// 把重要程度標章與引用證據合併回畫面。失敗或離線時靜默，畫面維持原樣。
const noData = (imp) => !imp || imp.source === 'none'
async function enrich() {
  const token = ++enrichToken
  const d = data.value
  const results = [...d.before.results, ...d.after.results]
  const seedMissing = noData(d.seed.importance)
  const rows = [...new Set([...(seedMissing ? [d.seed.row] : []), ...results.filter((r) => seedMissing || noData(r.importance)).map((r) => r.row)])].slice(0, 60)
  enrichFilled.value = 0
  if (!rows.length) { enrichState.value = 'idle'; return }
  enrichState.value = 'loading'
  try {
    const e = await api.enrich(rows, d.seed.row)
    if (token !== enrichToken) return // 已換範圍或重新載入
    let filled = 0
    const imp = e.importance || {}, ev = e.evidence || {}
    if (imp[d.seed.row] && !noData(imp[d.seed.row])) d.seed.importance = imp[d.seed.row]
    for (const r of results) {
      const ni = imp[r.row]
      if (ni && !noData(ni)) { if (noData(r.importance)) filled++; r.importance = ni }
      const ne = ev[r.row]
      if (ne) r.evidence = { cites_seed: ne.cites_seed ?? r.evidence?.cites_seed ?? null, cited_by_seed: ne.cited_by_seed ?? r.evidence?.cited_by_seed ?? null }
    }
    enrichFilled.value = filled
    enrichState.value = 'done'
  } catch (err) { if (token === enrichToken) enrichState.value = 'idle' }
}
async function toggleRel() {
  if (relOn.value) { relOn.value = false; return }
  relOn.value = true
  if (relState.value === 'done') return
  relState.value = 'loading'
  try {
    const r = await api.relations(data.value.seed.row, allResults.value.map((x) => x.row))
    rel.value = Object.fromEntries(r.results.map((x) => [x.row, x]))
    relMeta.value = r; relState.value = 'done'
  } catch (e) { relState.value = llmState(e); relOn.value = false }
}
function reseed(r) {
  const t = [...trail.value, props.row].slice(-6).join(',')
  router.push({ path: `/vertical/${r.row}`, query: { trail: t } })
}
function jump(row) {
  nextTick(() => {
    document.querySelector(`[data-row="${row}"]`)?.scrollIntoView({ block: 'center' })
    flash.value = row; setTimeout(() => (flash.value = null), 1300)
  })
}
// 從脈絡圖點選：那篇被「只看有引用證據的」藏起來時先取消篩選，再捲過去
function pickFromMap(row) {
  const r = allResults.value.find((x) => x.row === row)
  if (onlyEvidence.value && r && !hasEv(r)) onlyEvidence.value = false
  jump(row)
}
async function makeDraft() {
  drawer.value = true; draftState.value = 'loading'; draft.value = null; copied.value = false
  try { draft.value = await api.relatedWork(data.value.seed.row, picked.value); draftState.value = 'done' }
  catch (e) { draftState.value = llmState(e) }
}
async function copyDraft() {
  const text = draft.value.paragraph + '\n\n' + draft.value.references.map((r) => `[${r.n}] ${r.citation}`).join('\n')
  try { await navigator.clipboard.writeText(text); copied.value = true; setTimeout(() => (copied.value = false), 1800) } catch (e) {}
}
const draftRows = computed(() => (draft.value?.references ?? []).map((r) => r.row))
// 分組大綱（契約 C2 groups）；cites 與 references[].n 同一套編號，對不上的編號略過
const draftGroups = computed(() => (draft.value?.groups ?? [])
  .map((g) => ({ name: g.name, cites: (g.cites ?? []).filter((n) => draft.value.references.some((r) => r.n === n)) }))
  .filter((g) => g.name && g.cites.length))
const rowOfRef = (n) => draft.value?.references.find((r) => r.n === n)?.row ?? null
watch(scope, () => load(true))
onMounted(() => load())
</script>
<template>
  <div v-if="state === 'error'" class="card state"><b>載入這篇論文失敗</b>論文編號可能不存在，或後端沒有啟動。
    <div class="row" style="justify-content:center;margin-top:12px"><button class="btn" @click="load()">重試</button><router-link to="/" class="btn quiet">回首頁</router-link></div>
  </div>
  <div v-else-if="state === 'loading'" class="stack"><div class="sk" style="height:170px"></div><div class="sk" style="height:150px"></div><div class="cols"><div class="sk" style="height:400px"></div><div class="sk" style="height:400px"></div></div></div>
  <div v-else class="stack">
    <nav v-if="trail.length" class="trail" data-testid="breadcrumb" aria-label="走過的種子">
      <span class="mute small">走過的路：</span>
      <template v-for="t in trail" :key="t"><router-link :to="`/vertical/${t}`" class="chip" :title="titleOf(t)">{{ titleOf(t) }}</router-link><span class="mute">→</span></template>
      <span class="chip accent">目前</span>
    </nav>

    <section class="card seed" data-testid="seed">
      <div class="spread" style="align-items:flex-start">
        <div class="eyebrow">種子論文</div>
        <div class="row"><span v-for="l in data.seed.labels" :key="l" class="chip">{{ l }}</span></div>
      </div>
      <h1>{{ data.seed.title }}</h1>
      <div class="paper-meta" style="font-size:14px">{{ authorsShort(data.seed.authors, 8) }}・首次上傳 {{ data.seed.v1 }}</div>
      <p v-if="data.seed.abstract" class="abs" :class="{ open: absOpen }">{{ detex(data.seed.abstract) }}</p>
      <div class="row" style="margin-top:10px">
        <ImportanceBadge :importance="data.seed.importance" />
        <button v-if="(data.seed.abstract || '').length > 260" class="btn quiet sm" type="button" @click="absOpen = !absOpen">{{ absOpen ? '收合摘要' : '展開摘要' }}</button>
        <a :href="arxivUrl(data.seed.arxiv_id)" target="_blank" rel="noopener" class="btn quiet sm">在 arXiv 開啟 ↗</a>
      </div>
    </section>

    <section class="card">
      <div class="spread" style="margin-bottom:6px">
        <h3>這篇論文在時間上的位置</h3>
        <span class="mute small num">前 {{ data.before.results.length }} 篇・後 {{ data.after.results.length }} 篇</span>
      </div>
      <TimeAxis :seed="data.seed" :before="data.before.results" :after="data.after.results" :hot="hot" @hover="hot = $event" @pick="jump" />
    </section>

    <section class="toolbar card" :aria-busy="refreshing">
      <div class="row">
        <span class="mute small">搜尋範圍</span>
        <div class="seg" role="group" aria-label="搜尋範圍" data-testid="scope">
          <button type="button" :aria-pressed="scope === 'all'" @click="scope = 'all'" data-testid="scope-all">全 arXiv</button>
          <button v-for="l in data.seed.labels.slice(0, 3)" :key="l" type="button" :aria-pressed="scope === l" @click="scope = l" :data-testid="`scope-${l}`">只看 {{ l }}</button>
        </div>
        <span v-if="refreshing" class="mute small">更新中<span class="dots"></span></span>
        <span v-else-if="enrichState === 'loading'" class="mute small" data-testid="enrich-note">補抓引用資料中<span class="dots"></span></span>
        <span v-else-if="enrichState === 'done' && enrichFilled" class="mute small" data-testid="enrich-note" title="這些論文原本沒有 OpenAlex 資料，剛剛即時查詢補上">已即時補上 {{ enrichFilled }} 篇的引用資料</span>
      </div>
      <div class="row">
        <label class="check"><input type="checkbox" v-model="onlyEvidence" data-testid="only-evidence" /> 只看有引用證據的</label>
        <button class="btn" :class="relOn ? 'ai' : 'ghost'" type="button" :aria-pressed="relOn" :disabled="relState === 'loading' || relState === 'unavailable'" @click="toggleRel" data-testid="order-llm">
          <svg width="13" height="13" viewBox="0 0 14 14" fill="currentColor" aria-hidden="true"><path d="M7 0l1.6 4.4L13 6l-4.4 1.6L7 12 5.4 7.6 1 6l4.4-1.6z"/></svg>
          <span v-if="relState === 'loading'">AI 解讀中（{{ allResults.length }} 篇）<span class="dots"></span></span>
          <span v-else-if="relOn">已依 AI 解讀的關係排序</span>
          <span v-else-if="relState === 'error'">重試 AI 解讀關係</span>
          <span v-else>AI 解讀關係</span>
        </button>
      </div>
    </section>
    <div v-if="relState === 'unavailable'" class="mute small" data-testid="rel-off">AI 解讀目前無法使用（離線模式且沒有快取）。向量搜尋與引用證據不受影響。</div>
    <div v-if="relState === 'error'" class="mute small" data-testid="rel-retry">{{ AI.retry }}（再按一次「AI 解讀關係」）。</div>
    <div v-if="relOn && relState === 'done'" class="row legend" data-testid="rel-legend">
      <span v-for="(v, k) in REL" :key="k" class="row" style="gap:6px" :title="v.hint"><span class="reltag" :style="{ background: v.color }">{{ v.label }}</span><span class="mute small num">{{ relCounts[k] ?? 0 }}</span></span>
      <span class="mute small">・AI 生成，請核對原文・{{ relMeta?.model }}</span>
    </div>
    <LineageMap v-if="relOn && relState === 'done'" :seed="data.seed" :papers="allResults" :rel="rel" :hot="hot" @hover="hot = $event" @pick="pickFromMap" />

    <div class="cols" :style="{ opacity: refreshing ? 0.5 : 1 }">
      <section v-for="col in COLS" :key="col.key" :data-testid="`col-${col.key}`" class="stack" style="--g:10px">
        <header class="colhead" :class="col.key">
          <div>
            <h2>{{ col.key === 'before' ? '←' : '' }} {{ col.title }} {{ col.key === 'after' ? '→' : '' }}</h2>
            <div class="mute small">{{ col.sub }}</div>
          </div>
          <div class="mute small num" style="text-align:right">{{ evCount(col.key) }} 篇有引用證據</div>
        </header>
        <QueryInspector :query="data[col.key].query" :purpose="col.key" :context="{ shown: data[col.key].results.length }" />
        <article v-for="(r, i) in view(col.key)" :key="r.row" class="paper" data-testid="result" :data-row="r.row"
                 :class="{ hot: hot === r.row, flash: flash === r.row, dim: relOn && rel[r.row]?.relation === 'lexical_only', sel: picked.includes(r.row) }"
                 @mouseenter="hot = r.row" @mouseleave="hot = null">
          <div class="row" style="align-items:flex-start;flex-wrap:nowrap">
            <span class="rank">{{ i + 1 }}</span>
            <div style="min-width:0;flex:1">
              <div class="row" style="align-items:flex-start;flex-wrap:nowrap;justify-content:space-between">
                <a href="#" class="paper-title" @click.prevent="reseed(r)" :title="'以這篇為新的種子'">{{ r.title }}</a>
                <label class="pick" :title="'選取後可產生 related work 草稿'"><input type="checkbox" :value="r.row" v-model="picked" :data-testid="`pick-${r.row}`" /><span>{{ picked.includes(r.row) ? '已選' : '選取' }}</span></label>
              </div>
              <div class="paper-meta">{{ authorsShort(r.authors) }}・{{ r.v1 }}・<b>{{ gap(r.v1_ts, data.seed.v1_ts) }}</b></div>
              <div class="paper-foot">
                <span v-if="r.evidence?.cited_by_seed" class="chip good" title="OpenAlex 的引用資料顯示種子論文引用了這篇">✓ 被種子引用</span>
                <span v-if="r.evidence?.cites_seed" class="chip good" title="OpenAlex 的引用資料顯示這篇引用了種子論文">✓ 引用了種子</span>
                <span v-if="!hasEv(r)" class="chip plain" title="沒有找到引用關係；只知道標題語意相近">僅標題相似</span>
                <span class="simbar"><i><b :style="{ width: Math.round(Math.max(0, Math.min(1, r.similarity)) * 100) + '%' }"></b></i>相似度 {{ r.similarity.toFixed(2) }}</span>
                <ImportanceBadge :importance="r.importance" />
                <span class="acts"><a :href="arxivUrl(r.arxiv_id)" target="_blank" rel="noopener" class="small">arXiv ↗</a>
                  <button class="btn ghost sm" type="button" @click="reseed(r)" data-testid="reseed">以此為種子 →</button></span>
              </div>
              <div v-if="relOn && rel[r.row]" class="reason">
                <span class="reltag" :style="{ background: REL[rel[r.row].relation]?.color }">{{ REL[rel[r.row].relation]?.label ?? rel[r.row].relation }}</span>
                <span>{{ rel[r.row].reason }}</span>
              </div>
            </div>
          </div>
        </article>
        <div v-if="!view(col.key).length" class="card state">
          <b>{{ onlyEvidence && data[col.key].results.length ? '這一側沒有帶引用證據的結果' : col.empty }}</b>
          <span v-if="onlyEvidence && data[col.key].results.length">取消「只看有引用證據的」可以看到 {{ data[col.key].results.length }} 篇標題相似的論文。</span>
          <span v-else-if="scope !== 'all'">試試把搜尋範圍改成「全 arXiv」。</span>
        </div>
      </section>
    </div>
  </div>

  <transition name="up">
    <div v-if="picked.length && !drawer" class="tray" data-testid="tray">
      <span>已選 <b class="num">{{ picked.length }}</b> 篇</span>
      <button class="btn quiet sm" type="button" @click="picked = []">清除</button>
      <button class="btn" type="button" @click="makeDraft" data-testid="draft-go">AI 草擬 related work</button>
    </div>
  </transition>
  <transition name="fade"><div v-if="drawer" class="drawer-back" @click="drawer = false"></div></transition>
  <transition name="slide">
    <aside v-if="drawer" class="drawer" role="dialog" aria-label="related work 草稿" data-testid="drawer">
      <div class="drawer-head spread">
        <div><div class="ai-head">AI 草稿</div><h2>Related work 段落</h2></div>
        <button class="icon-btn" type="button" aria-label="關閉" @click="drawer = false" data-testid="drawer-close">✕</button>
      </div>
      <div class="drawer-body stack">
        <div v-if="draftState === 'loading'" class="stack" aria-live="polite">
          <div class="mute">Claude 正在根據 {{ picked.length }} 篇摘要撰寫<span class="dots"></span></div>
          <div v-for="i in 6" :key="i" class="sk" :style="{ height: '14px', width: i === 6 ? '60%' : '100%' }"></div>
        </div>
        <div v-else-if="draftState === 'unavailable'" class="state"><b>AI 草擬目前無法使用</b>離線模式下只能重播已經產生過的草稿。</div>
        <div v-else-if="draftState === 'error'" class="state" data-testid="draft-retry"><b>{{ AI.retry }}</b><button class="btn" style="margin-top:8px" @click="makeDraft">重試</button></div>
        <div v-else-if="draft" data-testid="draft" class="stack">
          <div v-if="draftGroups.length" class="groups" data-testid="draft-groups">
            <div class="eyebrow" style="margin-bottom:6px">分組大綱</div>
            <ol>
              <li v-for="(g, i) in draftGroups" :key="i">
                <span class="gname">{{ g.name }}</span>
                <span class="gcites"><button v-for="n in g.cites" :key="n" class="cite" :class="{ on: rowOfRef(n) != null && rowOfRef(n) === hot }" type="button" :aria-label="`引用 ${n}`"
                  @mouseenter="hot = rowOfRef(n)" @mouseleave="hot = null" @focus="hot = rowOfRef(n)" @blur="hot = null">{{ n }}</button></span>
              </li>
            </ol>
          </div>
          <p class="ai-text" style="margin:0"><CiteText :text="draft.paragraph" :rows="draftRows" :active="hot" @hover="hot = $event" /></p>
          <div>
            <div class="eyebrow" style="margin-bottom:6px">參考文獻</div>
            <ol class="refs"><li v-for="r in draft.references" :key="r.n" :class="{ on: hot === r.row }"><span class="cite">{{ r.n }}</span><span>{{ detex(r.citation) }}</span></li></ol>
          </div>
          <div class="row">
            <button class="btn" type="button" @click="copyDraft" data-testid="copy">{{ copied ? '已複製 ✓' : '複製段落與文獻' }}</button>
            <span class="mute small">{{ draft.model }}・AI 生成草稿，內容只根據摘要，請核對原文後再使用。</span>
          </div>
        </div>
        <div v-if="pickedPapers.length" class="mute small">依據的論文：{{ pickedPapers.map((p) => p.title).join('；') }}</div>
      </div>
    </aside>
  </transition>
</template>
<style scoped>
.trail { display:flex; align-items:center; gap:6px; flex-wrap:wrap }
.trail .chip { max-width:220px; overflow:hidden; text-overflow:ellipsis }
.seed h1 { font-size:27px; margin:8px 0 6px }
.abs { color:var(--ink-2); max-width:86ch; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden }
.abs.open { display:block }
.toolbar { position:sticky; top:58px; z-index:20; display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; padding:10px 16px }
.check { display:inline-flex; align-items:center; gap:6px; cursor:pointer; color:var(--ink-2); font-size:13.5px }
.check input { width:15px; height:15px; accent-color:var(--accent) }
.legend { gap:14px }
.colhead { display:flex; justify-content:space-between; align-items:flex-end; gap:10px; padding-bottom:8px; border-bottom:2px solid var(--line-strong) }
.stack[style*="--g"] > * + * { margin-top:var(--g) }
.paper.sel { border-color:var(--accent); background:color-mix(in srgb,var(--accent-soft) 35%,var(--surface)) }
.acts { margin-left:auto; display:inline-flex; align-items:center; gap:10px; white-space:nowrap }
.pick { flex:none; display:inline-flex; align-items:center; gap:5px; font-size:12px; color:var(--mute); cursor:pointer; border:1px solid var(--line); border-radius:999px; padding:1px 9px 1px 7px; white-space:nowrap }
.pick:hover { border-color:var(--accent-line); color:var(--accent) }
.pick input { width:13px; height:13px; accent-color:var(--accent); margin:0 }
.paper.sel .pick { background:var(--accent); border-color:var(--accent); color:var(--accent-ink) }
.refs { list-style:none; padding:0; margin:0 }
.refs li { display:flex; gap:8px; padding:6px 8px; border-radius:8px; font-size:13.5px }
.refs li.on { background:var(--accent-soft) }
.refs .cite { flex:none; margin-top:3px; cursor:default }
.groups ol { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:4px; counter-reset:g }
.groups li { display:flex; justify-content:space-between; align-items:center; gap:10px; padding:6px 10px; border-radius:8px; background:var(--ai-soft); border:1px solid var(--ai-line); font-size:13.5px; counter-increment:g }
.groups .gname { font-weight:600; color:var(--ink) }
.groups .gname::before { content:counter(g) '. '; color:var(--ai); font-weight:700 }
.groups .gcites { flex:none; white-space:nowrap }
.groups .cite { cursor:default }
@media (max-width:900px) { .toolbar { position:static } }
</style>
