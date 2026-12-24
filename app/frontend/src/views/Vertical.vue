<script setup>
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import { authorsShort, detex, gap, arxivUrl } from '../lib/format.js'
import { placeSeed, remember, titleOf } from '../lib/journey.js'
import { copyText } from '../lib/exporting.js'
import { notify } from '../lib/notice.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'
import TimeMap from '../components/TimeMap.vue'
import CiteText from '../components/CiteText.vue'
import LineageMap from '../components/LineageMap.vue'
import { llmState, AI } from '../lib/llm.js'
import { nameOf } from '../lib/categories.js'
import { paperItem, saveAll } from '../lib/library.js'
import { setTitle } from '../lib/title.js'
import SaveButton from '../components/SaveButton.vue'
import CopyBib from '../components/CopyBib.vue'

const props = defineProps({ row: String })
const route = useRoute()
const router = useRouter()

const data = ref(null)
const state = ref('loading') // loading | ready | error
const refreshing = ref(false)
// 範圍與「只看有引用證據」放在網址（?scope=&ev=1），重新整理、返回、分享連結時都還在
const inUrl = (get, set) => computed({ get: () => get(route.query), set: (v) => router.replace({ query: { ...route.query, ...set(v) } }) })
const scope = inUrl((q) => String(q.scope || 'all'), (v) => ({ scope: v === 'all' ? undefined : v })) // 'all'、類別代碼，或 'author:<作者 ID>'
const onlyEvidence = inUrl((q) => q.ev === '1', (v) => ({ ev: v ? '1' : undefined }))
const relOn = ref(false)
const rel = ref({}) // row -> { relation, reason }
const relState = ref('idle') // idle | loading | done | unavailable（離線且沒有快取）| error（暫時失敗，可重試）
const picked = ref([])
const draft = ref(null)
const draftState = ref('idle') // idle | loading | done | unavailable | error
const drawer = ref(null) // 草稿側欄（<dialog>）
const copied = ref('') // 按下複製後的結果
const hot = ref(null)
const flash = ref(null)
const sel = ref(null) // 右側詳細資料顯示的論文 row；null = 種子
const abstracts = ref({}) // row -> 摘要（選取時才抓）
const authors = ref([]) // 種子的作者 [{ id, name, count }]；沒有作者資料時為空
let enrichToken = 0

const trail = computed(() => (route.query.trail ? String(route.query.trail).split(',').filter(Boolean) : []))
const REL = {
  method_precursor: { label: '方法前身', color: 'var(--rel-precursor)', hint: '種子的方法直接建立在它之上' },
  same_problem: { label: '同問題・不同方法', color: 'var(--rel-same)', hint: '同一問題，做法不同' },
  extension: { label: '延伸／應用', color: 'var(--rel-ext)', hint: '延伸或應用了種子的方法' },
  lexical_only: { label: '字面相似', color: 'var(--rel-lex)', hint: '標題用詞接近，內容關聯不大' },
}
const RANK = { method_precursor: 0, extension: 1, same_problem: 2, lexical_only: 3 }
const COLS = [
  { key: 'before', title: '前人研究', empty: '沒有更早的相似論文。' },
  { key: 'after', title: '後續研究', empty: '沒有更晚的相似論文。' },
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

let alive = true // 離開這一頁後才回來的結果不採用，否則會改到下一頁的標題與麵包屑
onUnmounted(() => { alive = false })
const names = api.paperAuthors(Number(props.row)).then((r) => { authors.value = r }).catch(() => {}) // 沒有作者索引時只顯示姓名文字
let shownScope = 'all' // 目前的結果屬於哪個範圍
async function load() {
  const want = scope.value, keep = !!data.value // 換範圍時留著目前的結果，載入後再換掉
  if (keep) refreshing.value = true; else state.value = 'loading'
  try {
    const kind = want === 'all' ? 'all' : want.startsWith('author:') ? 'author' : 'category'
    const d = await api.vertical(Number(props.row), kind, kind === 'all' ? null : want.replace(/^author:/, ''))
    if (!alive || scope.value !== want) return
    data.value = d; shownScope = want
    setTitle(d.seed.title)
    remember(d.seed.row, d.seed.title)
    for (const r of [...d.before.results, ...d.after.results]) remember(r.row, r.title)
    if (!allResults.value.some((r) => r.row === sel.value)) sel.value = null
    rel.value = {}; relOn.value = false; relState.value = 'idle'; picked.value = picked.value.filter((r) => [...d.before.results, ...d.after.results].some((x) => x.row === r))
    state.value = 'ready'
    enrich()
    names.then(() => { if (alive) placeSeed(d.seed, authors.value) })
  } catch (e) {
    if (!alive || scope.value !== want) return
    if (want === 'all' && !keep) state.value = 'error'
    else { // 網址裡的範圍不存在，或換範圍時失敗
      notify(keep ? '載入失敗，維持原本的範圍。' : '這個範圍載入失敗，改為全 arXiv。', { bad: true })
      scope.value = shownScope
    }
  }
  refreshing.value = false
}
// 補抓引用資料（契約 C3）：沒有 OpenAlex 紀錄的列（種子沒有時全部重算證據）即時查，
// 把重要程度標章與引用證據合併回畫面，不另外顯示狀態。失敗或離線時靜默，畫面維持原樣。
const noData = (imp) => !imp || imp.source === 'none'
async function enrich() {
  const token = ++enrichToken
  const d = data.value
  const results = [...d.before.results, ...d.after.results]
  const seedMissing = noData(d.seed.importance)
  const rows = [...new Set([...(seedMissing ? [d.seed.row] : []), ...results.filter((r) => seedMissing || noData(r.importance)).map((r) => r.row)])].slice(0, 60)
  if (!rows.length) return
  try {
    const e = await api.enrich(rows, d.seed.row)
    if (token !== enrichToken) return // 已換範圍或重新載入
    const imp = e.importance || {}, ev = e.evidence || {}
    if (imp[d.seed.row] && !noData(imp[d.seed.row])) d.seed.importance = imp[d.seed.row]
    for (const r of results) {
      const ni = imp[r.row]
      if (ni && !noData(ni)) r.importance = ni
      const ne = ev[r.row]
      if (ne) r.evidence = { cites_seed: ne.cites_seed ?? r.evidence?.cites_seed ?? null, cited_by_seed: ne.cited_by_seed ?? r.evidence?.cited_by_seed ?? null }
    }
  } catch (err) { /* 補抓失敗不影響瀏覽 */ }
}
// 選取一篇：右側顯示摘要與證據（再點一次回到種子）
async function select(row, toggle = true) {
  sel.value = toggle && sel.value === row ? null : row
  if (sel.value == null || abstracts.value[row] != null) return
  try { const p = await api.paper(row); abstracts.value = { ...abstracts.value, [row]: p.abstract || '' } } catch (e) { abstracts.value = { ...abstracts.value, [row]: '' } }
}
const sideOf = (row) => (data.value?.before.results.some((r) => r.row === row) ? 'before' : 'after')
const detail = computed(() => {
  if (!data.value) return null
  const r = allResults.value.find((x) => x.row === sel.value)
  if (!r) return { ...data.value.seed, seed: true }
  return { ...r, side: sideOf(r.row), abstract: abstracts.value[r.row] }
})
const scopeAuthor = computed(() => (scope.value.startsWith('author:') ? authors.value.find((a) => 'author:' + a.id === scope.value) : null))
const linkedAuthors = computed(() => authors.value.filter((a) => a.id))
function pickScopeAuthor(e) { scope.value = e.target.value || 'all' }
async function toggleRel() {
  if (relOn.value) { relOn.value = false; return }
  relOn.value = true
  if (relState.value === 'done') return
  relState.value = 'loading'
  try {
    const r = await api.relations(data.value.seed.row, allResults.value.map((x) => x.row))
    rel.value = Object.fromEntries(r.results.map((x) => [x.row, x]))
    relState.value = 'done'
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
// 從脈絡圖點選：那篇被「只看有引用證據」藏起來時先取消篩選，再捲過去
function pickFromMap(row) {
  const r = allResults.value.find((x) => x.row === row)
  if (onlyEvidence.value && r && !hasEv(r)) onlyEvidence.value = false
  select(row, false)
  jump(row)
}
const savePicked = () => saveAll(allResults.value.filter((r) => picked.value.includes(r.row)).map(paperItem))
async function makeDraft() {
  if (!drawer.value.open) drawer.value.showModal()
  draftState.value = 'loading'; draft.value = null; copied.value = ''
  try { draft.value = await api.relatedWork(data.value.seed.row, picked.value); draftState.value = 'done' }
  catch (e) { draftState.value = llmState(e) }
}
async function copyDraft() {
  const text = draft.value.paragraph + '\n\n' + draft.value.references.map((r) => `[${r.n}] ${r.citation}`).join('\n')
  copied.value = (await copyText(text)) ? '已複製' : '瀏覽器不允許複製，請直接選取文字。'
  setTimeout(() => (copied.value = ''), 4000)
}
const draftRows = computed(() => (draft.value?.references ?? []).map((r) => r.row))
// 分組大綱（契約 C2 groups）；cites 與 references[].n 同一套編號，對不上的編號略過
const draftGroups = computed(() => (draft.value?.groups ?? [])
  .map((g) => ({ name: g.name, cites: (g.cites ?? []).filter((n) => draft.value.references.some((r) => r.n === n)) }))
  .filter((g) => g.name && g.cites.length))
const rowOfRef = (n) => draft.value?.references.find((r) => r.n === n)?.row ?? null
watch(scope, (v) => { // 換到別頁時網址的範圍也會變，不必重查
  if (route.params.row !== props.row) return
  if (data.value && v === shownScope) refreshing.value = false; else load()
})
onMounted(load)
</script>
<template>
  <div v-if="state === 'error'" class="panel state"><b>論文載入失敗</b>編號不存在或後端未啟動。
    <div class="row" style="justify-content:center;margin-top:12px"><button class="btn" @click="load()">重試</button><router-link to="/" class="btn quiet">回首頁</router-link></div>
  </div>
  <div v-else-if="state === 'loading'" class="stack"><div class="sk" style="height:84px;max-width:820px"></div><div class="sk" style="height:380px"></div><div class="cols"><div class="sk" style="height:400px"></div><div class="sk" style="height:400px"></div></div></div>
  <div v-else class="stack">
    <nav v-if="trail.length" class="trail" data-testid="breadcrumb" aria-label="種子路徑">
      <span class="mute small">種子路徑</span>
      <template v-for="t in trail" :key="t"><router-link :to="`/vertical/${t}`" class="chip" :title="titleOf(t)">{{ titleOf(t) }}</router-link><span class="mute">→</span></template>
      <span class="chip plain">目前</span>
    </nav>

    <header class="seed" data-testid="seed">
      <h1 class="serif">{{ data.seed.title }}</h1>
      <div class="smeta">
        <span v-if="authors.length" data-testid="seed-authors"><template v-for="(a, i) in authors.slice(0, 8)" :key="i"><template v-if="i">、</template><router-link v-if="a.id" :to="`/timeline/author/${a.id}`" :title="`${a.name} 的時間軸（${a.count} 篇）`">{{ a.name }}</router-link><template v-else>{{ a.name }}</template></template><template v-if="authors.length > 8"> 等 {{ authors.length }} 人</template></span>
        <span v-else>{{ authorsShort(data.seed.authors, 8) }}</span>
        <span class="num">首次上傳 {{ data.seed.v1 }}</span>
        <router-link v-for="l in data.seed.labels" :key="l" class="chip code" :to="`/timeline/category/${l}`" :title="nameOf(l)">{{ l }}</router-link>
        <ImportanceBadge :importance="data.seed.importance" />
        <span class="row sact"><SaveButton :item="paperItem(data.seed)" what="論文" /><CopyBib :paper="data.seed" /></span>
      </div>
      <details v-if="data.seed.abstract" class="sabs"><summary>摘要</summary>{{ detex(data.seed.abstract) }}</details>
    </header>

    <section class="toolbar" :aria-busy="refreshing">
      <div class="row">
        <span class="label">範圍</span>
        <div class="seg sm" role="group" aria-label="範圍" data-testid="scope">
          <button type="button" :aria-pressed="scope === 'all'" @click="scope = 'all'" data-testid="scope-all">全 arXiv</button>
          <button v-for="l in data.seed.labels.slice(0, 3)" :key="l" type="button" :aria-pressed="scope === l" @click="scope = l" :data-testid="`scope-${l}`">只看 {{ l }}</button>
        </div>
        <select v-if="linkedAuthors.length" class="pickauth" :class="{ on: scopeAuthor }" :value="scopeAuthor ? scope : ''" @change="pickScopeAuthor" aria-label="只看某位作者" data-testid="scope-author">
          <option value="">只看作者…</option>
          <option v-for="a in linkedAuthors" :key="a.id" :value="'author:' + a.id">{{ a.name }}（{{ a.count }} 篇）</option>
        </select>
        <span v-if="refreshing" class="mute small">更新中<span class="dots"></span></span>
      </div>
      <div class="row">
        <label class="check"><input type="checkbox" v-model="onlyEvidence" data-testid="only-evidence" /> 只看有引用證據</label>
        <button class="btn sm quiet" :class="{ on: relOn }" type="button" :aria-pressed="relOn" :disabled="relState === 'loading' || relState === 'unavailable'" @click="toggleRel" data-testid="order-llm">
          <span v-if="relState === 'loading'">判讀中（{{ allResults.length }} 篇）<span class="dots"></span></span>
          <span v-else-if="relOn">已依關係排序</span>
          <span v-else-if="relState === 'error'">重試判讀</span>
          <span v-else>AI 判讀關係</span>
        </button>
      </div>
    </section>
    <div v-if="relState === 'unavailable'" class="mute small" data-testid="rel-off">AI 判讀無法使用（離線且無快取）。</div>
    <div v-if="relState === 'error'" class="mute small" data-testid="rel-retry">AI 判讀{{ AI.failed }}。</div>
    <div v-if="relOn && relState === 'done'" class="row legend" data-testid="rel-legend">
      <span v-for="(v, k) in REL" :key="k" class="row" style="gap:6px" :title="v.hint"><span class="reltag" :style="{ background: v.color }">{{ v.label }}</span><span class="mute small num">{{ relCounts[k] ?? 0 }}</span></span>
    </div>

    <div class="work" :style="{ opacity: refreshing ? 0.5 : 1 }">
      <div class="lead">
        <section class="panel"><TimeMap :seed="data.seed" :before="view('before')" :after="view('after')" :hot="hot" :sel="sel" @hover="hot = $event" @pick="pickFromMap" /></section>
        <LineageMap v-if="relOn && relState === 'done'" :seed="data.seed" :papers="allResults" :rel="rel" :hot="hot" @hover="hot = $event" @pick="pickFromMap" />
      </div>
      <aside v-if="detail" class="panel detail" :class="detail.side" data-testid="detail" aria-live="polite">
        <div class="spread"><span class="label side">{{ detail.seed ? '種子論文的摘要' : detail.side === 'before' ? '前人研究' : '後續研究' }}</span>
          <button v-if="!detail.seed" class="link-btn small" type="button" @click="sel = null">回到種子</button></div>
        <template v-if="!detail.seed">
          <h2 class="serif">{{ detail.title }}</h2>
          <div class="mute">{{ authorsShort(detail.authors, 6) }}</div>
          <div class="mute num">{{ detail.v1 }}・{{ gap(detail.v1_ts, data.seed.v1_ts) }}・相似度 {{ detail.similarity.toFixed(2) }}</div>
        </template>
        <div v-if="!detail.seed" class="row dchips">
          <span v-if="detail.evidence?.cited_by_seed" class="chip good">種子引用了這篇</span>
          <span v-if="detail.evidence?.cites_seed" class="chip good">這篇引用了種子</span>
          <span v-if="!hasEv(detail)" class="chip plain">無引用證據</span>
          <ImportanceBadge :importance="detail.importance" />
          <span v-for="l in detail.labels" :key="l" class="chip code">{{ l }}</span>
        </div>
        <div v-if="relOn && rel[detail.row]" class="reason"><span class="reltag" :style="{ background: REL[rel[detail.row].relation]?.color }">{{ REL[rel[detail.row].relation]?.label }}</span><span>{{ rel[detail.row].reason }}</span></div>
        <div class="dabs">
          <template v-if="detail.abstract">{{ detex(detail.abstract) }}</template>
          <span v-else-if="detail.abstract === ''" class="mute">沒有摘要。</span>
          <template v-else><div v-for="i in 5" :key="i" class="sk" :style="{ height: '12px', margin: '8px 0', width: i === 5 ? '55%' : '100%' }"></div></template>
        </div>
        <div class="row dact">
          <button v-if="!detail.seed" class="btn sm" type="button" @click="reseed(detail)">設為種子 →</button>
          <a :href="arxivUrl(detail.arxiv_id)" target="_blank" rel="noopener" class="btn quiet sm">arXiv ↗</a>
          <template v-if="!detail.seed"><SaveButton :item="paperItem(detail)" what="論文" /><CopyBib :key="detail.row" :paper="detail" /></template>
        </div>
      </aside>

      <div class="cols">
        <p class="mute small hint">選取論文後，可一次收藏或草擬 related work。</p>
        <section v-for="col in COLS" :key="col.key" :data-testid="`col-${col.key}`">
          <header class="colhead" :class="col.key">
            <h2>{{ col.title }}</h2>
            <span class="mute small num">{{ evCount(col.key) }}／{{ data[col.key].results.length }} 篇有引用證據</span>
          </header>
          <QueryInspector :query="data[col.key].query" :purpose="col.key" :context="{ shown: data[col.key].results.length, authorName: scopeAuthor?.name }" />
          <div v-if="view(col.key).length" class="list">
            <article v-for="(r, i) in view(col.key)" :key="r.row" class="paper" data-testid="result" :data-row="r.row"
                     :class="{ hot: hot === r.row || sel === r.row, flash: flash === r.row, dim: relOn && rel[r.row]?.relation === 'lexical_only', sel: picked.includes(r.row) }"
                     @mouseenter="hot = r.row" @mouseleave="hot = null">
              <div class="paper-in">
                <span class="rank">{{ i + 1 }}</span>
                <div>
                  <button type="button" class="paper-title" :aria-expanded="sel === r.row" title="看摘要" @click="select(r.row)">{{ r.title }}</button>
                  <div class="paper-meta">{{ authorsShort(r.authors, 3) }}・<span class="nb">{{ r.v1 }}</span>・<span class="nb">{{ gap(r.v1_ts, data.seed.v1_ts) }}</span></div>
                  <div class="paper-foot">
                    <span v-if="r.evidence?.cited_by_seed" class="chip good" title="種子引用了這篇">✓ 被種子引用</span>
                    <span v-if="r.evidence?.cites_seed" class="chip good" title="這篇引用了種子">✓ 引用種子</span>
                    <span v-if="!hasEv(r)" class="chip plain" title="與種子之間沒有引用關係，只有標題相似">無引用證據</span>
                    <span class="simbar"><i><b :style="{ width: Math.round(Math.max(0, Math.min(1, r.similarity)) * 100) + '%' }"></b></i>相似度 {{ r.similarity.toFixed(2) }}</span>
                    <ImportanceBadge :importance="r.importance" />
                  </div>
                  <div v-if="relOn && rel[r.row]" class="reason">
                    <span class="reltag" :style="{ background: REL[rel[r.row].relation]?.color }">{{ REL[rel[r.row].relation]?.label ?? rel[r.row].relation }}</span>
                    <span>{{ rel[r.row].reason }}</span>
                  </div>
                  <p v-if="sel === r.row" class="inabs">{{ abstracts[r.row] != null ? detex(abstracts[r.row]) || '沒有摘要。' : '載入摘要中…' }}</p>
                  <div class="acts">
                    <label class="pick"><input type="checkbox" :value="r.row" v-model="picked" :data-testid="`pick-${r.row}`" />{{ picked.includes(r.row) ? '已選' : '選取' }}</label>
                    <button class="link-btn" type="button" @click="reseed(r)" data-testid="reseed">設為種子 →</button>
                  </div>
                </div>
                <SaveButton :item="paperItem(r)" />
              </div>
            </article>
          </div>
          <div v-else class="panel state">
            <b>{{ onlyEvidence && data[col.key].results.length ? '沒有帶引用證據的論文' : col.empty }}</b>
            <span v-if="onlyEvidence && data[col.key].results.length">取消「只看有引用證據」可看其餘 {{ data[col.key].results.length }} 篇。</span>
            <span v-else-if="scope !== 'all'">可改用「全 arXiv」範圍。</span>
          </div>
        </section>
      </div>
    </div>
  </div>

  <transition name="up">
    <div v-if="picked.length" class="tray" data-testid="tray">
      <span class="nb">已選 <b class="num">{{ picked.length }}</b> 篇</span>
      <button class="btn quiet sm" type="button" @click="picked = []">清除</button>
      <button class="btn quiet sm" type="button" @click="savePicked" data-testid="picked-save">收藏</button>
      <button class="btn" type="button" @click="makeDraft" data-testid="draft-go">AI 草擬 related work</button>
    </div>
  </transition>
  <!-- 原生 dialog：焦點移入與歸還、Esc 關閉、背後內容不可操作都由瀏覽器處理；點背景時事件的目標是 dialog 本身 -->
  <dialog ref="drawer" class="drawer" aria-labelledby="draft-title" data-testid="drawer" @click.self="drawer.close()">
    <div class="drawer-in">
      <div class="drawer-head spread">
        <h2 id="draft-title">Related work 草稿</h2>
        <button class="icon-btn" type="button" aria-label="關閉" @click="drawer.close()" data-testid="drawer-close">✕</button>
      </div>
      <div class="drawer-body stack">
        <div v-if="draftState === 'loading'" class="stack" aria-live="polite">
          <div class="mute">草擬中（{{ picked.length }} 篇摘要）<span class="dots"></span></div>
          <div v-for="i in 6" :key="i" class="sk" :style="{ height: '14px', width: i === 6 ? '60%' : '100%' }"></div>
        </div>
        <div v-else-if="draftState === 'unavailable'" class="state"><b>AI 草擬無法使用</b>離線且無快取。</div>
        <div v-else-if="draftState === 'error'" class="state" data-testid="draft-retry"><b>{{ AI.failed }}</b><button class="btn" style="margin-top:8px" @click="makeDraft">重試</button></div>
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
          <p class="ai-text" style="margin:14px 0 0"><CiteText :text="draft.paragraph" :rows="draftRows" :active="hot" @hover="hot = $event" /></p>
          <div>
            <div class="eyebrow" style="margin-bottom:6px">參考文獻</div>
            <ol class="refs"><li v-for="r in draft.references" :key="r.n" :class="{ on: hot === r.row }"><span class="cite">{{ r.n }}</span><span>{{ detex(r.citation) }}</span></li></ol>
          </div>
          <div class="row">
            <button class="btn" type="button" @click="copyDraft" data-testid="copy">複製草稿</button>
            <span class="mute" role="status">{{ copied }}</span>
          </div>
        </div>
      </div>
    </div>
  </dialog>
</template>
<style scoped>
.trail { display:flex; align-items:center; gap:6px; flex-wrap:wrap }
.trail .chip { max-width:220px; overflow:hidden; text-overflow:ellipsis; display:inline-block }
.seed h1 { font-size:30px; font-weight:600; line-height:1.25; max-width:1100px; text-wrap:pretty }
.smeta { display:flex; flex-wrap:wrap; align-items:center; gap:4px 14px; margin-top:8px; font-size:14px; color:var(--ink-2) }
.toolbar { position:sticky; top:var(--top); z-index:20; display:flex; justify-content:space-between; gap:8px 16px; flex-wrap:wrap; padding:9px 0; background:var(--bg); border-bottom:1px solid var(--line) }
.pickauth { font:inherit; font-size:12.5px; padding:4px 8px; border:1px solid var(--line-strong); border-radius:var(--radius-sm); background:var(--surface); color:var(--ink-2); max-width:210px }
.pickauth.on { border-color:var(--ink); color:var(--ink); font-weight:600 }
.check { display:inline-flex; align-items:center; gap:6px; min-height:24px; cursor:pointer; color:var(--ink-2); font-size:13.5px }
.check input, .pick input { width:14px; height:14px; accent-color:var(--accent); margin:0 }
.legend { gap:14px }
.cols { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:24px; align-items:start }
.hint { grid-column:1/-1; margin:0 0 -12px } .sact { gap:8px }
/* 左：時間圖與兩欄清單；右：選取論文的摘要，捲動時固定 */
.work { display:grid; grid-template-columns:minmax(0,1fr) 340px; grid-template-areas:"lead detail" "cols detail"; gap:20px 24px; align-items:start; transition:opacity .15s }
.lead { grid-area:lead; min-width:0 } .lead > * + * { margin-top:16px }
.detail { grid-area:detail; position:sticky; top:calc(var(--top) + 58px); max-height:calc(100vh - var(--top) - 76px); display:flex; flex-direction:column; gap:7px; border-top:3px solid var(--ink) }
.detail.before { border-top-color:var(--past) } .detail.after { border-top-color:var(--next) }
.detail.before .side { color:var(--past) } .detail.after .side { color:var(--next-ink) }
.detail h2 { font-size:19px; font-weight:600; line-height:1.35 }
.dchips { gap:6px } .dabs { overflow:auto; min-height:60px; font-size:14px; line-height:1.65; color:var(--ink-2); border-top:1px solid var(--line); padding-top:9px }
.dact { padding-top:4px }
.work > .cols { grid-area:cols }
.colhead { display:flex; justify-content:space-between; align-items:baseline; gap:10px; padding-bottom:6px; border-bottom:2px solid var(--past) }
.colhead.after { border-color:var(--next) }
section > .qi { margin:9px 0 10px }
.paper-title { font-size:16px }
.acts { display:flex; justify-content:space-between; align-items:center; margin-top:7px; font-size:12.5px }
.pick { display:inline-flex; align-items:center; gap:5px; min-height:24px; color:var(--ink-2); cursor:pointer }
.sabs { display:none; font-size:14px; color:var(--ink-2); max-width:80ch; margin-top:8px } .sabs summary { cursor:pointer; color:var(--accent); font-weight:600 }
.inabs { display:none; font-size:14px; color:var(--ink-2) }
@media (max-width:1180px) { .work { grid-template-columns:minmax(0,1fr); grid-template-areas:"lead" "cols" } .detail { display:none } .inabs, .sabs { display:block } }
@media (max-width:760px) { .cols { grid-template-columns:minmax(0,1fr) } .toolbar { position:static } .seed h1 { font-size:24px } }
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
</style>
