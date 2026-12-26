<script setup>
// 我的收藏：論文、作者、類別、搜尋條件，可分清單、加筆記、匯出、匯入；最後一個分頁依收藏推薦論文。
// 分頁與清單放在網址（/library?tab=&list=）。訪客與登入後共用這一頁，差別只在資料存在哪裡（見 lib/library.js）。
import { ref, computed, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { errorText } from '../api.js'
import { account } from '../lib/account.js'
import {
  library, loadLibrary, loadContent, contentOf, createList, renameList, deleteList, assign, remove, guestCount, clearGuest,
  mergeGuest, mergeText, importData, portable, loginRoute, savedItem,
} from '../lib/library.js'
import { bibtex, toJson, fromJson, download, stamp, arxivIds } from '../lib/exporting.js'
import { nameOf } from '../lib/categories.js'
import { notify } from '../lib/notice.js'
import { usePopover } from '../lib/popover.js'
import SavedItem from '../components/SavedItem.vue'
import ListPicker from '../components/ListPicker.vue'
import Recommend from '../components/Recommend.vue'

const route = useRoute()
const router = useRouter()
const TABS = [['paper', '論文'], ['author', '作者'], ['category', '類別'], ['search', '搜尋條件']]
const SORTS = [['saved', '最近收藏'], ['date', '首次上傳'], ['cited', '被引次數'], ['title', '標題']]
const PAGE = 50

const tab = computed(() => (['author', 'category', 'search', 'recommend'].includes(route.query.tab) ? route.query.tab : 'paper'))
const tabName = computed(() => TABS.find(([k]) => k === tab.value)?.[1])
// 目前的清單：null = 全部；{ id: 'none' } = 沒有加入任何清單的
const list = computed(() => library.lists.find((l) => String(l.id) === route.query.list)
  ?? (route.query.list === 'none' && library.lists.length ? { id: 'none', name: '未加入清單' } : null))
const named = computed(() => (list.value && list.value.id !== 'none' ? list.value : null)) // 使用者自己建的清單
const go = (tab, id) => router.replace({ query: { ...(tab === 'paper' ? {} : { tab }), ...(id == null ? {} : { list: id }) } })
const setTab = (t) => go(t, list.value?.id)
const setList = (id) => go(tab.value, id)

const inList = (i, id) => id == null || (id === 'none' ? !i.lists.length : i.lists.includes(id))
const scoped = computed(() => library.items.filter((i) => inList(i, list.value?.id)))
const countIn = (id) => library.items.filter((i) => inList(i, id)).length
const papers = computed(() => scoped.value.filter((i) => i.kind === 'paper'))
const kindCount = (k) => scoped.value.filter((i) => i.kind === k).length

// ---------------------------------------------------------------- 清單內容

const text = ref('')
const onlyNoted = ref(false)
const sort = ref('saved')
const limit = ref(PAGE)
const contentError = ref('')
const ofTab = computed(() => scoped.value.filter((i) => i.kind === tab.value))
const anyNote = computed(() => ofTab.value.some((i) => i.note)) // 有筆記時才出現「只看有筆記的」
const SORT = {
  date: (a, b) => (contentOf(b)?.v1_ts ?? -1) - (contentOf(a)?.v1_ts ?? -1),
  cited: (a, b) => (contentOf(b)?.importance?.cited_by_count ?? -1) - (contentOf(a)?.importance?.cited_by_count ?? -1),
  title: (a, b) => a.label.localeCompare(b.label, 'en'),
}
const shown = computed(() => {
  const words = text.value.toLowerCase().split(/\s+/).filter(Boolean)
  const hay = (i) => { const d = contentOf(i); return [i.label, i.note, d?.authors, d?.labels?.join(' '), i.kind === 'category' && nameOf(i.key)].filter(Boolean).join(' ').toLowerCase() }
  const all = onlyNoted.value && anyNote.value ? ofTab.value.filter((i) => i.note) : ofTab.value
  const out = words.length ? all.filter((i) => { const h = hay(i); return words.every((w) => h.includes(w)) }) : all
  return tab.value === 'paper' && SORT[sort.value] ? [...out].sort(SORT[sort.value]) : out // sort 是穩定排序，同分時維持最近收藏的在前
})
async function fetchContent() {
  contentError.value = ''
  try { await loadContent(ofTab.value) } catch (e) { contentError.value = errorText(e) }
}
watch(ofTab, fetchContent, { immediate: true })
watch([tab, () => list.value?.id, text, onlyNoted], () => { limit.value = PAGE })

// ---------------------------------------------------------------- 多選

const idOf = (i) => `${i.kind}|${i.key}`
const pickedIds = ref(new Set())
const picked = computed(() => shown.value.filter((i) => pickedIds.value.has(idOf(i))))
const allPicked = computed(() => !!shown.value.length && picked.value.length === shown.value.length)
function pick(i, on) { const s = new Set(pickedIds.value); on ? s.add(idOf(i)) : s.delete(idOf(i)); pickedIds.value = s }
const pickAll = (on) => { pickedIds.value = new Set(on ? shown.value.map(idOf) : []) }
watch([tab, () => list.value?.id], () => pickAll(false))
function removePicked() { const items = picked.value; pickAll(false); remove(items) }
async function unlistPicked() {
  const { id, name } = named.value, items = picked.value
  pickAll(false)
  if (await assign(id, items, false)) notify(`已從清單「${name}」移出 ${items.length} 筆，收藏還在。`, { action: { label: '復原', run: () => assign(id, items, true) } })
}

// ---------------------------------------------------------------- 清單的新增、改名、刪除

const form = ref(null) // { mode: 'new' | 'rename' | 'delete', name, error, busy }
const field = ref(null)
function openForm(mode) { form.value = { mode, name: mode === 'rename' ? list.value.name : '', error: '', busy: false }; nextTick(() => [field.value].flat()[0]?.focus()) }
async function submitForm() {
  const f = form.value
  if (!f || f.busy) return
  f.busy = true
  try {
    if (f.mode === 'new') notify(`已新增清單「${(await createList(f.name)).name}」。`) // 留在原本的畫面，可以接著把收藏加進去
    else if (f.mode === 'rename') await renameList(list.value.id, f.name)
    else { const { id, name } = list.value; if (await deleteList(id)) { setList(null); notify(`已刪除清單「${name}」，裡面的收藏還在。`) } }
    if (form.value === f) form.value = null
  } catch (e) { f.error = errorText(e) }
  f.busy = false
}
watch(() => list.value?.id, () => { form.value = null })

// ---------------------------------------------------------------- 匯出、匯入、併入訪客收藏

const { open: menuOpen, root: menuRoot, close: closeMenu } = usePopover()
const file = ref(null)
const busy = ref(false)
async function exportBib(items) {
  menuOpen.value = false
  try {
    await loadContent(items)
    const known = items.map(contentOf).filter(Boolean)
    download(`papers-${stamp()}.bib`, bibtex(known), 'application/x-bibtex')
    notify(`已匯出 ${known.length} 篇論文。` + (known.length < items.length ? `${items.length - known.length} 篇不在目前的資料裡，已略過。` : ''))
  } catch (e) { notify('匯出失敗：' + errorText(e), { bad: true }) }
}
function exportJson() {
  menuOpen.value = false
  download(`library-${stamp()}.json`, toJson(portable()), 'application/json')
}
async function importFile(e) {
  const f = e.target.files[0]
  e.target.value = ''
  menuOpen.value = false
  if (!f) return
  await run(async () => importData(fromJson(await f.text())), '匯入失敗：')
}
async function run(job, failed) {
  if (busy.value) return false
  busy.value = true
  try { notify(mergeText(await job())); return true } catch (e) {
    if (e.status !== 401) notify(failed + errorText(e), { bad: true }) // 登入過期另有說明，附登入按鈕
    return false
  } finally { busy.value = false }
}

// 匯入論文：貼上 arXiv 編號、網址或 BibTeX；看著某個清單時一併加入那個清單
const adding = ref(false)
const pasted = ref('')
const pasteBox = ref(null)
const bibFile = ref(null)
const missing = ref([]) // 上次匯入時資料裡沒有的編號
const ids = computed(() => arxivIds(pasted.value))
const target = computed(() => named.value?.name ?? null)
function openAdd() { menuOpen.value = false; adding.value = true; missing.value = []; nextTick(() => pasteBox.value?.focus()) }
async function readBib(e) {
  const f = e.target.files[0]
  e.target.value = ''
  if (f) pasted.value = await f.text()
}
async function addPapers() {
  const want = ids.value, now = Date.now()
  const items = want.map((key, i) => ({ kind: 'paper', key, row: null, label: key, note: '', saved_at: now - i, lists: target.value ? [target.value] : [] })) // 依貼上的順序排列
  if (!(await run(() => importData({ items, lists: [] }), '匯入失敗：'))) return
  missing.value = want.filter((key) => !savedItem('paper', key))
  pasted.value = ''
  if (!missing.value.length) adding.value = false
  setTab('paper')
}
const dropGuest = ref(false) // 訪客收藏刪掉前再確認一次
</script>
<template>
  <div class="lib">
    <header class="spread">
      <h1>我的收藏</h1>
      <div ref="menuRoot" class="more" @keydown.esc="closeMenu">
        <button type="button" class="btn quiet sm" :aria-expanded="menuOpen" :disabled="busy" data-testid="export-menu" @click="menuOpen = !menuOpen">匯出與匯入</button>
        <div v-if="menuOpen" class="pop">
          <button type="button" :disabled="!papers.length" data-testid="export-bib" @click="exportBib(papers)"><b>匯出 BibTeX</b><span class="mute">{{ list ? `「${list.name}」的` : '全部' }} {{ papers.length }} 篇論文</span></button>
          <button type="button" :disabled="!library.items.length" data-testid="export-json" @click="exportJson"><b>匯出 JSON</b><span class="mute">全部收藏、清單與筆記，可再匯入</span></button>
          <button type="button" data-testid="import-papers" @click="openAdd"><b>匯入論文</b><span class="mute">貼上 arXiv 編號、網址或 BibTeX</span></button>
          <button type="button" data-testid="import-json" @click="file.click()"><b>匯入 JSON</b><span class="mute">與目前的收藏合併</span></button>
        </div>
        <input ref="file" type="file" accept=".json,application/json" hidden data-testid="import-file" @change="importFile" />
      </div>
    </header>
    <p v-if="account.ready && !account.known" class="bad-text where" data-testid="offline-note">無法連線到後端，目前只顯示存在這個瀏覽器的收藏。帳號的收藏會在連上後出現。</p>
    <p v-else-if="account.ready && !account.user" class="mute where" data-testid="guest-note">收藏存在這個瀏覽器，清除瀏覽資料時會一起刪除。<router-link :to="loginRoute()">登入</router-link>後可存到帳號，換裝置也看得到。</p>

    <div v-if="account.user && guestCount" class="panel row merge" data-testid="guest-merge">
      <span>這個瀏覽器還有 {{ guestCount }} 筆登入前的收藏。</span>
      <template v-if="!dropGuest">
        <button type="button" class="btn sm" :disabled="busy" @click="run(mergeGuest, '沒有加入帳號：')">加入帳號</button>
        <button type="button" class="btn quiet sm" @click="dropGuest = true">刪除</button>
      </template>
      <template v-else><span>確定刪除？無法復原。</span><button type="button" class="btn sm" @click="clearGuest(); dropGuest = false">刪除</button><button type="button" class="btn quiet sm" @click="dropGuest = false">取消</button></template>
    </div>

    <form v-if="adding" class="panel add" data-testid="add-papers" @submit.prevent="addPapers">
      <label for="paste"><b>匯入論文</b><span class="mute">{{ target ? `會一併加入清單「${target}」。` : '貼上文獻清單，依 arXiv 編號加入收藏。' }}</span></label>
      <textarea id="paste" ref="pasteBox" v-model="pasted" class="input" rows="4" spellcheck="false" placeholder="arXiv 編號、網址或 BibTeX，一次可以多筆" data-testid="paste"></textarea>
      <div class="row">
        <button class="btn sm" type="submit" :disabled="!ids.length || busy" data-testid="add-go">{{ busy ? '匯入中' : ids.length ? `匯入 ${ids.length} 篇` : '匯入' }}</button>
        <button class="btn quiet sm" type="button" @click="bibFile.click()">讀取 .bib 檔</button>
        <button class="btn quiet sm" type="button" @click="adding = false">取消</button>
        <span v-if="pasted.trim() && !ids.length" class="bad-text small">找不到 arXiv 編號，例如 1301.3781 或 cs/0112017。</span>
      </div>
      <p v-if="missing.length" class="small" role="status" data-testid="missing">{{ missing.length }} 篇不在資料裡（資料到 2022 年 10 月）：{{ missing.slice(0, 20).join('、') }}{{ missing.length > 20 ? '…' : '' }}</p>
      <input ref="bibFile" type="file" accept=".bib,.txt,text/plain" hidden data-testid="bib-file" @change="readBib" />
    </form>

    <div v-if="library.state === 'loading'" class="stack"><div v-for="i in 5" :key="i" class="sk" style="height:78px"></div></div>
    <div v-else-if="library.state === 'error'" class="panel state"><b>收藏載入失敗</b>請確認後端已啟動。<div style="margin-top:10px"><button class="btn" @click="loadLibrary">重試</button></div></div>
    <div v-else-if="!library.items.length && !library.lists.length" class="panel state" data-testid="library-empty">
      <b>還沒有收藏</b>在論文、作者、類別或搜尋結果旁按
      <svg class="ico" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" role="img" aria-label="收藏圖示"><path d="M4 2.2h8v11.6l-4-3-4 3z"/></svg>，就會出現在這裡。
      <div class="row" style="justify-content:center;margin-top:14px"><router-link to="/search" class="btn">搜尋論文</router-link><router-link to="/" class="btn quiet">瀏覽類別</router-link><button type="button" class="btn quiet" @click="openAdd">匯入論文</button></div>
    </div>

    <div v-else class="body">
      <aside aria-label="清單">
        <div class="spread"><h2>清單</h2><button type="button" class="link-btn small" data-testid="list-new" @click="openForm('new')">新增清單</button></div>
        <form v-if="form?.mode === 'new'" class="lform" @submit.prevent="submitForm" @keydown.esc="form = null">
          <input ref="field" v-model="form.name" class="input" maxlength="60" :class="{ bad: form.error }" placeholder="例如：待讀" aria-label="新清單名稱" data-testid="list-name" />
          <div class="row"><button class="btn sm" type="submit" :disabled="form.busy" data-testid="list-save">新增</button><button class="btn quiet sm" type="button" @click="form = null">取消</button></div>
          <span v-if="form.error" class="bad-text small" role="alert">{{ form.error }}</span>
        </form>
        <ul>
          <li><button type="button" :aria-pressed="!list" @click="setList(null)"><span>全部收藏</span><span class="num">{{ library.items.length }}</span></button></li>
          <li v-for="l in library.lists" :key="l.id"><button type="button" :aria-pressed="list?.id === l.id" data-testid="list" @click="setList(l.id)"><span>{{ l.name }}</span><span class="num">{{ countIn(l.id) }}</span></button></li>
          <li v-if="library.lists.length"><button type="button" :aria-pressed="list?.id === 'none'" @click="setList('none')"><span>未加入清單</span><span class="num">{{ countIn('none') }}</span></button></li>
        </ul>
      </aside>

      <section class="main">
        <div v-if="named" class="row lhead">
          <form v-if="form?.mode === 'rename'" class="row" @submit.prevent="submitForm" @keydown.esc="form = null">
            <input ref="field" v-model="form.name" class="input" maxlength="60" :class="{ bad: form.error }" aria-label="清單名稱" data-testid="list-name" />
            <button class="btn sm" type="submit" :disabled="form.busy" data-testid="list-save">儲存</button><button class="btn quiet sm" type="button" @click="form = null">取消</button>
            <span v-if="form.error" class="bad-text small" role="alert">{{ form.error }}</span>
          </form>
          <template v-else>
            <h2>{{ list.name }}</h2>
            <template v-if="form?.mode === 'delete'"><span class="small">刪除這個清單？裡面的收藏會留著。</span><button class="btn sm" type="button" :disabled="form.busy" data-testid="list-delete-go" @click="submitForm">刪除清單</button><button class="btn quiet sm" type="button" @click="form = null">取消</button></template>
            <template v-else><button class="link-btn small" type="button" data-testid="list-rename" @click="openForm('rename')">重新命名</button><button class="link-btn small" type="button" data-testid="list-delete" @click="openForm('delete')">刪除清單</button></template>
          </template>
        </div>
        <div class="seg tabs" role="group" aria-label="收藏種類">
          <button v-for="[k, n] in TABS" :key="k" type="button" :aria-pressed="tab === k" :data-testid="`tab-${k}`" @click="setTab(k)">{{ n }} <span class="num">{{ kindCount(k) }}</span></button>
          <button type="button" :aria-pressed="tab === 'recommend'" data-testid="tab-recommend" @click="setTab('recommend')">推薦論文</button>
        </div>

        <template v-if="tab === 'recommend'">
          <Recommend v-if="papers.length" :key="list?.id ?? 'all'" :papers="papers" :into="named" />
          <div v-else class="panel state"><b>{{ list ? '這個清單沒有論文' : '還沒有收藏論文' }}</b>收藏至少一篇論文後，會依標題找出相近的論文。</div>
        </template>
        <template v-else>
          <div v-if="ofTab.length" class="row tools">
            <label class="check all"><input type="checkbox" :checked="allPicked" :indeterminate="picked.length > 0 && !allPicked" data-testid="pick-all" @change="pickAll($event.target.checked)" /> 全選</label>
            <input v-model="text" class="input find" type="search" :placeholder="tab === 'paper' ? '在標題、作者、筆記中尋找' : '在名稱、筆記中尋找'" aria-label="在收藏中尋找" data-testid="library-find" />
            <label v-if="anyNote" class="check"><input v-model="onlyNoted" type="checkbox" data-testid="only-noted" /> 只看有筆記的</label>
            <label v-if="tab === 'paper'" class="mute sort">排序 <select v-model="sort" class="input" data-testid="library-sort"><option v-for="[k, n] in SORTS" :key="k" :value="k">{{ n }}</option></select></label>
          </div>
          <div v-if="contentError" class="mute small err">作者、被引次數等內容載入失敗：{{ contentError }}<button class="btn quiet sm" type="button" @click="fetchContent">重試</button></div>
          <div v-if="shown.length" class="list">
            <SavedItem v-for="i in shown.slice(0, limit)" :key="idOf(i)" :item="i" :picked="pickedIds.has(idOf(i))" @update:picked="pick(i, $event)" @list="setList" />
          </div>
          <div v-else class="panel state"><b>{{ ofTab.length ? `沒有符合「${text}」的收藏` : list ? `這個清單沒有${tabName}` : `還沒有收藏${tabName}` }}</b></div>
          <button v-if="shown.length > limit" type="button" class="btn quiet next" @click="limit += PAGE">再顯示 {{ Math.min(PAGE, shown.length - limit) }} 筆</button>
        </template>
      </section>
    </div>

    <transition name="up">
      <div v-if="picked.length" class="tray" data-testid="library-tray">
        <span class="nb">已選 <b class="num">{{ picked.length }}</b> 筆</span>
        <button class="btn quiet sm" type="button" @click="pickAll(false)">清除</button>
        <ListPicker :items="picked" up />
        <button v-if="named" class="btn quiet sm" type="button" data-testid="picked-unlist" @click="unlistPicked">移出清單</button>
        <button v-if="tab === 'paper'" class="btn quiet sm" type="button" data-testid="picked-bib" @click="exportBib(picked)">匯出 BibTeX</button>
        <button class="btn quiet sm" type="button" data-testid="picked-remove" @click="removePicked">取消收藏</button>
      </div>
    </transition>
  </div>
</template>
<style scoped>
.lib { padding-top:10px }
.where { margin:4px 0 0; font-size:14px }
.more { position:relative }
.pop { position:absolute; right:0; top:calc(100% + 6px); z-index:25; width:270px; max-width:calc(100vw - 32px); padding:6px 0; background:var(--surface); border:1px solid var(--line-strong); border-radius:var(--radius); box-shadow:var(--shadow-lg) }
.pop button { display:flex; flex-direction:column; width:100%; padding:7px 16px; border:0; background:none; color:var(--ink); text-align:left; font-size:14px; line-height:1.45 }
.pop button:hover { background:var(--surface-2) } .pop button:disabled { opacity:.45; cursor:not-allowed }
.merge, .add { margin-top:16px }
.add { display:flex; flex-direction:column; gap:10px } .add label { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px } .add p { margin:0; color:var(--ink-2); overflow-wrap:anywhere }
.add textarea { font-family:var(--mono); font-size:13px; resize:vertical }
.lib > .stack, .lib > .state { margin-top:20px }
.ico { vertical-align:-2px; color:var(--ink) }
.body { display:grid; grid-template-columns:220px minmax(0,1fr); gap:22px 36px; align-items:start; margin-top:20px }
aside { position:sticky; top:76px } aside h2 { font-size:15px }
aside ul { list-style:none; margin:8px 0 0; padding:0; max-height:calc(100vh - 160px); overflow:auto }
aside li button { display:flex; justify-content:space-between; gap:10px; width:100%; padding:6px 10px; border:0; border-radius:var(--radius-sm); background:none; color:var(--ink-2); font-size:14px; text-align:left }
aside li button span:first-child { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
aside li button:hover { background:var(--surface-2) }
aside li button[aria-pressed="true"] { background:var(--ink); color:var(--surface) }
aside li button:focus-visible { outline-offset:-3px } aside li button[aria-pressed="true"]:focus-visible { outline-color:var(--surface) }
.lform { display:flex; flex-direction:column; gap:7px; margin-top:8px }
.lform .input { padding:6px 10px; font-size:14px }
.main { min-width:0 }
.lhead { margin-bottom:12px; min-height:32px } .lhead h2 { overflow-wrap:anywhere } .lhead .input { width:240px; padding:5px 10px }
.tabs { max-width:100%; overflow-x:auto } .tabs .num { margin-left:3px; font-weight:400 }
[data-testid="recommend"], .tabs + .state { margin-top:14px }
.tools { margin:14px 0 10px }
.check { display:inline-flex; align-items:center; gap:8px; min-height:24px; font-size:14px; color:var(--ink-2); white-space:nowrap; cursor:pointer } .check.all { padding-left:23px } .check input { width:15px; height:15px; margin:0; accent-color:var(--accent) }
.find { flex:1; min-width:170px; max-width:380px; padding:5px 10px; font-size:14px }
.sort { display:inline-flex; align-items:center; gap:8px; margin-left:auto; white-space:nowrap } .sort .input { width:auto; padding:5px 8px; font-size:13.5px }
.err { display:flex; align-items:center; gap:10px; margin-bottom:8px }
.main > .state { margin-top:14px }
.next { margin:14px auto 0; display:flex }
@media (max-width:860px) {
  .body { grid-template-columns:minmax(0,1fr) } aside { position:static }
  aside ul { display:flex; gap:6px; overflow-x:auto; padding-bottom:4px } aside li button { border:1px solid var(--line); white-space:nowrap; max-width:200px } aside li { flex:none }
}
@media (max-width:700px) {
  .check.all { padding-left:19px } .find { order:1; flex-basis:100%; max-width:none } .tabs button { padding:5px 9px }
}
</style>
