<script setup>
// 搜尋框：類別、作者、論文共用一個輸入框，建議分組列出；首頁用大尺寸，其他頁放在頂列。
// 都不符合時交給文字搜尋頁；看起來像句子時提供 AI 解析。
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, searchErrorText } from '../api.js'
import { matchCategories, nameOf } from '../lib/categories.js'
import { num, authorsShort } from '../lib/format.js'
import { isLlmOff } from '../lib/llm.js'
import AiParse from './AiParse.vue'

const props = defineProps({ hero: Boolean })
const canHover = matchMedia('(hover: hover)').matches // 觸控裝置不自動取得焦點，免得一打開就跳出鍵盤
const route = useRoute()
const router = useRouter()
const root = ref(null)
const q = ref('')
const all = ref(null)
const open = ref(false)
const active = ref(-1)
const llmOk = ref(true)
const nlState = ref('idle') // 見 AiParse
let asked = 0 // AI 解析的序號；等待時又改了文字或離開，就不採用回應

onMounted(async () => { try { all.value = await api.categories('') } catch (e) { /* 類別建議暫缺，論文搜尋仍可用 */ } })
function close() { open.value = false; asked++; nlState.value = 'idle'; if (!props.hero) q.value = '' }
function go(to) { router.push(to); close() }
watch(() => route.path, close)

const term = computed(() => q.value.trim().toLowerCase())
const catMatch = computed(() => matchCategories(all.value ?? [], term.value))
const cats = computed(() => catMatch.value.list)

const papers = ref(null)
const authors = ref([])
const state = ref('idle') // idle | loading | ready | off（論文搜尋失敗，err 說明原因）
const err = ref('')
let timer = null, token = 0
watch(term, (t) => {
  clearTimeout(timer)
  const my = ++token
  if (t.length < 3) { papers.value = null; authors.value = []; state.value = 'idle'; return }
  timer = setTimeout(() => {
    state.value = 'loading'
    const text = q.value.trim()
    // 作者索引沒建立（503）或舊後端沒有這個端點時，作者建議直接不出現
    if (/[a-zÀ-ɏ]/i.test(text)) api.authors(text, 4).then((r) => { if (my === token) authors.value = r }).catch(() => { if (my === token) authors.value = [] })
    else authors.value = []
    api.search(text, { k: 4 }).then((r) => { if (my === token) { papers.value = r; state.value = 'ready' } })
      .catch((e) => { if (my === token) { papers.value = null; state.value = 'off'; err.value = searchErrorText(e) } })
  }, 250)
})

// 論文標題是英文，一句中文描述對不到類別時，論文搜尋幫不上忙：AI 解析排在最前面，按 Enter 就執行
const nlFirst = computed(() => llmOk.value && !cats.value.length && /[一-鿿]{3,}/.test(q.value))
// 鍵盤用的扁平清單：順序與畫面相同
const items = computed(() => [
  ...(nlFirst.value ? [{ key: 'ai', run: parse }] : []),
  ...cats.value.map((c) => ({ key: 'c' + c.label, to: `/timeline/category/${c.label}` })),
  ...authors.value.map((a) => ({ key: 'a' + a.id, to: `/timeline/author/${a.id}` })),
  ...(papers.value?.results ?? []).map((p) => ({ key: 'p' + p.row, to: `/vertical/${p.row}` })),
])
// 還沒用方向鍵選的時候：中文描述選 AI 解析，類別代碼或名稱有相符時選第一個類別；其他不預選，Enter 就是「在論文中搜尋」
const preset = computed(() => (nlFirst.value ? 'ai' : cats.value.length && !catMatch.value.fuzzy ? 'c' + cats.value[0].label : null))
const activeKey = computed(() => items.value[active.value]?.key ?? preset.value)
function setActive(key) { active.value = items.value.findIndex((i) => i.key === key) }
function move(d) {
  const n = items.value.length
  if (!n) return
  const cur = items.value.findIndex((i) => i.key === activeKey.value)
  active.value = (cur + d + n) % n
}
function onEnter(e) {
  if (e.isComposing || e.keyCode === 229) return // 輸入法確認選字，不是送出（Safari 只有 keyCode）
  const it = items.value.find((i) => i.key === activeKey.value)
  if (it?.run) it.run()
  else if (it) go(it.to)
  else if (term.value) go(searchTo.value)
}
const searchTo = computed(() => ({ path: '/search', query: { q: q.value.trim() } }))
function onInput() { active.value = -1; asked++; nlState.value = 'idle'; open.value = true }
// 焦點移到框外才收合；按鈕停用或移除造成的失焦沒有 relatedTarget，不算離開（點擊框外由 onOutside 處理）
function onFocusout(e) { if (e.relatedTarget && !root.value?.contains(e.relatedTarget)) open.value = false }
function onOutside(e) { if (!root.value?.contains(e.target)) open.value = false }
onMounted(() => document.addEventListener('pointerdown', onOutside))
onUnmounted(() => { clearTimeout(timer); token++; asked++; document.removeEventListener('pointerdown', onOutside) })

// 有空白或中文句子、不像類別代碼時，提供 AI 解析
const looksLikeSentence = computed(() => term.value.length >= 4 && (/\s/.test(q.value.trim()) || /[一-鿿]{3,}/.test(q.value)))
const short = computed(() => { const s = q.value.trim(); return s.length > 24 ? s.slice(0, 24) + '…' : s })
async function parse() {
  if (nlState.value === 'loading') return
  const my = ++asked, text = q.value.trim()
  nlState.value = 'loading'
  try {
    const r = await api.parseQuery(text)
    if (my !== asked) return
    const years = { ...(r.year_from ? { from: r.year_from } : {}), ...(r.year_to ? { to: r.year_to } : {}) }
    if (r.entity_type === 'category' && r.entity_id) go({ path: `/timeline/category/${r.entity_id}`, query: years })
    // 解析不到類別，但有主題詞或年份：交給文字搜尋
    else if (r.query_text || r.year_from || r.year_to) go({ path: '/search', query: { q: r.query_text || text, ...years } })
    else nlState.value = 'unsupported'
  } catch (e) {
    if (my !== asked) return
    if (isLlmOff(e)) { llmOk.value = false; nlState.value = 'idle' } else nlState.value = 'error'
  }
}
const years = (a) => (a.first_year ? (a.first_year === a.last_year ? `${a.first_year}` : `${a.first_year}–${a.last_year}`) : '')
defineExpose({ fill(s) { q.value = s; onInput(); root.value?.querySelector('input')?.focus() } })
</script>
<template>
  <div ref="root" class="sbox" :class="{ big: hero }" role="search" @focusin="open = true" @focusout="onFocusout" @keydown.esc="open = false">
    <svg class="ico" width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5.5"/><path d="M12.5 12.5L16 16"/></svg>
    <input class="input" type="text" v-model="q" data-testid="cat-input" :autofocus="hero && canHover" autocomplete="off" spellcheck="false"
           :placeholder="hero ? '類別、作者、論文標題或一句描述' : '搜尋類別、作者或論文'" aria-label="搜尋類別、作者或論文"
           @input="onInput" @keydown.enter="onEnter" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" />
    <div v-if="open && term" class="suggest" data-testid="suggest" tabindex="-1">
      <AiParse v-if="nlFirst" first :class="{ on: activeKey === 'ai' }" :text="short" :state="nlState" @go="parse" @mouseenter="setActive('ai')" />
      <template v-if="cats.length">
        <div class="label g">{{ catMatch.fuzzy ? '拼法相近的類別' : '類別' }}</div>
        <ul data-testid="cat-list">
          <li v-for="c in cats" :key="c.label">
            <router-link :to="`/timeline/category/${c.label}`" class="sug" :class="{ on: activeKey === 'c' + c.label }" @mouseenter="setActive('c' + c.label)">
              <span class="t"><code>{{ c.label }}</code> {{ nameOf(c.label) }}</span><span class="m num">{{ num(c.count) }} 篇</span>
            </router-link>
          </li>
        </ul>
      </template>
      <template v-if="authors.length">
        <div class="label g">作者</div>
        <ul data-testid="author-suggest">
          <li v-for="a in authors" :key="a.id">
            <router-link :to="`/timeline/author/${a.id}`" class="sug" :class="{ on: activeKey === 'a' + a.id }" @mouseenter="setActive('a' + a.id)">
              <span class="t">{{ a.name }} <span class="m">{{ a.labels.join('、') }}</span></span><span class="m num">{{ num(a.count) }} 篇・{{ years(a) }}</span>
            </router-link>
          </li>
        </ul>
      </template>
      <div v-if="state === 'loading' && !papers" class="m g" data-testid="paper-loading">搜尋論文中<span class="dots"></span></div>
      <div v-if="state === 'off'" class="bad-text g small" data-testid="paper-error">{{ err }}</div>
      <div v-if="papers?.results?.length" data-testid="paper-suggest">
        <div class="label g">論文<span v-if="papers.query.corrections.length">（已更正 {{ papers.query.corrections.map((c) => c.from + ' → ' + c.to).join('、') }}）</span></div>
        <router-link v-for="p in papers.results" :key="p.row" :to="`/vertical/${p.row}`" class="sug paper-sug" :class="{ on: activeKey === 'p' + p.row }" @mouseenter="setActive('p' + p.row)">
          <span class="t serif">{{ p.title }}</span>
          <span class="m">{{ authorsShort(p.authors, 2) }}・{{ p.v1?.slice(0, 4) }}<template v-if="p.importance?.cited_by_count != null">・被引 {{ num(p.importance.cited_by_count) }}</template></span>
        </router-link>
      </div>
      <router-link v-if="term.length >= 3 && state !== 'off'" :to="searchTo" class="sug more" data-testid="search-all">在論文中搜尋「{{ short }}」→</router-link>
      <div v-else-if="all && !cats.length && term.length < 3" class="m g">沒有符合的類別。輸入 3 個字以上可搜尋論文與作者。</div>
      <AiParse v-if="!nlFirst && llmOk && (looksLikeSentence || (!cats.length && !authors.length))" :text="short" :state="nlState" @go="parse" />
      <div v-if="!llmOk" class="m g" data-testid="nl-off">AI 解析無法使用（離線且無快取），請直接選類別。</div>
    </div>
  </div>
</template>
<style scoped>
.sbox { position:relative }
.sbox .input { padding:7px 12px 7px 36px; font-size:14.5px; background:var(--surface-2); border-color:transparent }
.sbox .input:focus { background:var(--surface); border-color:var(--accent) }
.ico { position:absolute; left:11px; top:10px; color:var(--mute); pointer-events:none; z-index:1 }
.big .input { padding:15px 16px 15px 46px; font-size:17px; background:var(--surface); border-color:var(--line-strong); border-radius:var(--radius) }
.big .ico { left:17px; top:19px }
.suggest { position:absolute; left:0; right:0; top:calc(100% + 6px); z-index:35; padding:6px 0; background:var(--surface); border:1px solid var(--line-strong); border-radius:var(--radius); box-shadow:var(--shadow-lg); max-height:min(72vh,620px); overflow:auto; outline:none }
.suggest ul { list-style:none; margin:0; padding:0 }
.g { padding:7px 16px 3px }
.m { color:var(--mute); font-size:12.5px }
.sug { display:flex; justify-content:space-between; align-items:baseline; gap:14px; padding:6px 16px; color:var(--ink) }
.sug:hover { text-decoration:none }
.sug.on, .nl.on { background:var(--surface-2) }
.sug .t { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.sug > .m { flex:none }
.sug code { font-size:13px; font-weight:600; margin-right:6px }
.paper-sug { flex-direction:column; gap:0 }
.paper-sug .t { font-size:15.5px; max-width:100% }
.more { color:var(--accent); font-weight:600; font-size:14px }
@media (max-width:700px) { .suggest { position:fixed; left:12px; right:12px; top:60px } .big .suggest { position:absolute; left:0; right:0; top:calc(100% + 6px) } }
</style>
