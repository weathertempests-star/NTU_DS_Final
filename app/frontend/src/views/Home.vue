<script setup>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api.js'
import SearchBox from '../components/SearchBox.vue'
import MiniTimeline from '../components/MiniTimeline.vue'
import { nameOf, groupOf, FEATURED, FEATURED_AUTHORS } from '../lib/categories.js'
import { num, compact } from '../lib/format.js'
import { library, linkOf } from '../lib/library.js'

const box = ref(null)
const all = ref(null)
const loadError = ref(false)
const showAll = ref(false)
const lines = ref({}) // 類別 → /timeline 回應
const authors = ref([])
const FROM = 1993, TO = 2022
const TICKS = [1995, 2000, 2005, 2010, 2015, 2020]
const EXAMPLES = ['cs.CL', '電腦視覺', 'atention is all you need', '2018 到 2022 年自然語言處理的轉變']

async function load() {
  loadError.value = false
  try { all.value = await api.categories('') } catch (e) { loadError.value = true }
}
onMounted(() => {
  load()
  for (const f of FEATURED) api.timeline('category', f.label).then((d) => { lines.value = { ...lines.value, [f.label]: d } }).catch(() => {})
  // 作者索引不存在時這一區不顯示
  Promise.all(FEATURED_AUTHORS.map((id) => api.author(id).catch(() => null))).then((r) => { authors.value = r.filter(Boolean) })
})
const countOf = computed(() => Object.fromEntries((all.value ?? []).map((c) => [c.label, c.count])))
const featured = computed(() => FEATURED.filter((f) => !all.value || countOf.value[f.label]))
const top = computed(() => (all.value ?? []).slice(0, 18))
const maxCount = computed(() => all.value?.[0]?.count ?? 1)
const grouped = computed(() => {
  const g = {}
  for (const c of all.value ?? []) (g[groupOf(c.label)] ??= []).push(c)
  return Object.entries(g).sort((a, b) => b[1].reduce((s, c) => s + c.count, 0) - a[1].reduce((s, c) => s + c.count, 0))
})
const KIND = { paper: '論文', author: '作者', category: '類別', search: '搜尋條件' }
const recent = computed(() => library.items.slice(0, 6))
const tick = (y) => ((y - FROM + 0.5) / (TO - FROM + 1)) * 100 + '%'
</script>
<template>
  <section class="hero">
    <h1>看研究何時轉向，<br class="br" />查論文的前後研究</h1>
    <p class="lead">arXiv 1986–2022 年的 2,138,591 篇論文，可依類別、作者或單篇論文查詢。</p>
    <SearchBox ref="box" hero />
    <div class="ex small">
      <span class="mute">範例</span>
      <button v-for="s in EXAMPLES" :key="s" class="chip" type="button" @click="box.fill(s)">{{ s }}</button>
    </div>
  </section>

  <section v-if="recent.length" class="sec saves" data-testid="recent-saves">
    <div class="spread"><h2>最近收藏</h2><router-link to="/library" class="small">全部收藏 →</router-link></div>
    <ul>
      <li v-for="i in recent" :key="i.kind + i.key"><router-link :to="linkOf(i) ?? '/library'"><span class="chip">{{ KIND[i.kind] }}</span><span class="t">{{ i.kind === 'category' ? `${i.label} ${nameOf(i.key)}` : i.label }}</span></router-link></li>
    </ul>
  </section>

  <section class="sec">
    <div class="spread">
      <h2>四個類別的轉向年份</h2>
      <div class="legend mute small"><span><i class="sw count"></i>每年論文數（各列比例不同）</span><span><i class="sw major"></i>明顯轉向的年份</span></div>
    </div>
    <div class="minis">
      <router-link v-for="f in featured" :key="f.label" :to="{ path: `/timeline/category/${f.label}`, query: { year: f.year } }" class="mrow" :data-testid="`start-${f.label}`">
        <span class="mhead"><b>{{ nameOf(f.label) }}</b><span class="mute small"><code>{{ f.label }}</code><span v-if="countOf[f.label]" class="num">　{{ num(countOf[f.label]) }} 篇</span></span></span>
        <span class="mplot"><MiniTimeline v-if="lines[f.label]" :data="lines[f.label]" :from="FROM" :to="TO" :mark="f.year" /><span v-else class="sk" style="display:block;height:74px"></span></span>
        <span class="mhint">{{ f.hint }}</span>
      </router-link>
      <div class="maxis" aria-hidden="true"><span></span><span class="ticks num"><i v-for="y in TICKS" :key="y" :style="{ left: tick(y) }">{{ y }}</i></span><span></span></div>
    </div>
  </section>

  <section v-if="authors.length" class="sec" data-testid="author-starts">
    <h2>從作者開始</h2>
    <div class="agrid">
      <router-link v-for="a in authors" :key="a.id" :to="`/timeline/author/${a.id}`" class="arow">
        <b>{{ a.name }}</b>
        <span class="mute small num">{{ num(a.count) }} 篇・{{ a.first_year }}–{{ a.last_year }}</span>
        <span class="mute small">{{ a.labels.map((l) => nameOf(l) || l).join('、') }}</span>
      </router-link>
    </div>
  </section>

  <section class="sec">
    <div class="spread">
      <h2>{{ showAll ? '全部類別' : '論文最多的類別' }}</h2>
      <button v-if="all" class="btn quiet sm" type="button" @click="showAll = !showAll" data-testid="toggle-all">{{ showAll ? '收合' : `全部 ${all.length} 個` }}</button>
    </div>
    <div v-if="loadError" class="panel state"><b>類別清單載入失敗</b>請確認後端已啟動。<div style="margin-top:10px"><button class="btn" @click="load">重試</button></div></div>
    <div v-else-if="!all" class="sk" style="height:220px;margin-top:12px"></div>
    <div v-else-if="!showAll" class="cats">
      <router-link v-for="c in top" :key="c.label" :to="`/timeline/category/${c.label}`" class="cat">
        <code :title="c.label">{{ c.label }}</code><span class="cn">{{ nameOf(c.label) || groupOf(c.label) }}</span>
        <span class="cb"><i :style="{ width: (c.count / maxCount) * 100 + '%' }"></i></span><span class="num cc">{{ compact(c.count) }}</span>
      </router-link>
    </div>
    <div v-else>
      <div v-for="[g, list] in grouped" :key="g" class="grp">
        <h3>{{ g }} <span class="mute">{{ list.length }}</span></h3>
        <div class="cats">
          <router-link v-for="c in list" :key="c.label" :to="`/timeline/category/${c.label}`" class="cat">
            <code :title="c.label">{{ c.label }}</code><span class="cn">{{ nameOf(c.label) }}</span>
            <span class="cb"><i :style="{ width: (c.count / maxCount) * 100 + '%' }"></i></span><span class="num cc">{{ compact(c.count) }}</span>
          </router-link>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.hero { max-width:760px; padding:44px 0 0 }
.hero h1 { font-size:40px; line-height:1.25; font-weight:700 }
.lead { color:var(--ink-2); font-size:16px; margin:12px 0 22px }
.ex { display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-top:12px }
.ex .mute { font-size:12.5px; margin-right:2px } .ex .chip { padding:3px 11px; font-size:13px }
.sec { margin-top:52px }
.saves ul { list-style:none; margin:8px 0 0; padding:0; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 36px }
.saves a { display:flex; align-items:center; gap:10px } .saves li a { padding:8px 0; border-top:1px solid var(--line); color:var(--ink) }
.saves li a:hover { text-decoration:none; color:var(--accent) } .saves .t { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.legend { display:flex; flex-wrap:wrap; gap:4px 16px }
.sw { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:5px; vertical-align:-1px }
.sw.count { background:var(--series-count) } .sw.major { background:var(--series-shift) }
.minis { margin-top:12px; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius) }
.mrow, .maxis { display:grid; grid-template-columns:190px minmax(0,1fr) 210px; gap:24px; padding:14px 20px }
.mrow { color:var(--ink); border-bottom:1px solid var(--line); align-items:center }
.mrow:hover { text-decoration:none; background:var(--surface-2) }
.mhead b { display:block; line-height:1.4 }
.mhint { font-size:13.5px; color:var(--ink-2) }
.maxis { padding-top:5px; padding-bottom:9px }
.ticks { position:relative; height:17px; font-size:12px; color:var(--mute) }
.ticks i { position:absolute; font-style:normal; transform:translateX(-50%) }
.agrid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:0 28px; margin-top:8px }
.arow { display:flex; flex-direction:column; padding:10px 0; border-top:1px solid var(--line-strong); color:var(--ink) }
.arow:hover { text-decoration:none } .arow:hover b { color:var(--accent) }
.cats { columns:3; column-gap:36px; margin-top:10px }
.cat { display:grid; grid-template-columns:138px minmax(0,1fr) 54px 44px; gap:10px; align-items:center; padding:6px 0; border-bottom:1px solid var(--line); color:var(--ink); break-inside:avoid; font-size:13.5px }
.cat:hover { text-decoration:none } .cat:hover code, .cat:hover .cn { color:var(--accent) }
.cat code { font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
.cn { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:var(--ink-2) }
.cb { height:4px; background:var(--line); border-radius:2px; overflow:hidden } .cb i { display:block; height:100%; background:var(--series-count) }
.cc { text-align:right; color:var(--mute); font-size:12.5px }
.grp { margin-top:22px }
@media (max-width:1100px) { .cats { columns:2 } .agrid { grid-template-columns:repeat(2,minmax(0,1fr)) } }
@media (max-width:700px) { .ex { gap:8px } .ex .chip { padding:5px 11px; font-size:13px } }
@media (max-width:480px) { .cat { grid-template-columns:auto minmax(0,1fr) auto } .cat .cb { display:none } }
@media (max-width:820px) {
  .hero { padding-top:20px } .hero h1 { font-size:29px } .br { display:none }
  .mrow, .maxis { grid-template-columns:minmax(0,1fr); gap:6px; padding:12px 14px } .maxis span:not(.ticks) { display:none }
  .cats { columns:1 } .saves ul { grid-template-columns:minmax(0,1fr) }
}
</style>
