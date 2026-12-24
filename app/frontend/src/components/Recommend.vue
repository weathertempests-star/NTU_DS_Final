<script setup>
// 推薦論文：最近收藏的論文各查一次（排除已收藏的），合併後排序；條件與排序方式由 QueryInspector 說明
import { ref, computed, onMounted, watch } from 'vue'
import { api, errorText, UserError } from '../api.js'
import { ofKind, loadContent, contentOf, paperItem } from '../lib/library.js'
import { nameOf } from '../lib/categories.js'
import { authorsShort } from '../lib/format.js'
import { YEAR_RANGES } from '../lib/query.js'
import SaveButton from './SaveButton.vue'
import QueryInspector from './QueryInspector.vue'
import ImportanceBadge from './ImportanceBadge.vue'

const props = defineProps({
  papers: { type: Array, required: true }, // 收藏的論文，最近收藏的在前
  into: Object, // 目前的清單 { id, name }；有的話，在這裡收藏的論文一併加入
})
const itemOf = (p) => ({ ...paperItem(p), ...(props.into ? { lists: [props.into.id] } : {}) })
const MAX = 12 // 後端一次最多收幾篇
const sign = () => props.papers.slice(0, MAX).map((i) => i.key).join() + '|' + ofKind('paper').map((i) => i.key).sort().join()
const ran = ref('') // 這份結果是依哪些收藏算的
const stale = computed(() => !!res.value && ran.value !== sign())
const cat = ref('')
const range = ref(0) // YEAR_RANGES 的位置 + 1；0 = 不限
const res = ref(null)
const state = ref('loading') // loading | ready | error
const error = ref('')
let token = 0

const rowOf = (i) => contentOf(i)?.row ?? null
const cats = computed(() => { // 收藏論文裡的類別，多的在前
  const c = {}
  for (const p of props.papers) for (const l of contentOf(p)?.labels ?? []) c[l] = (c[l] ?? 0) + 1
  return Object.keys(c).sort((a, b) => c[b] - c[a] || a.localeCompare(b)).slice(0, 20)
})
async function run() {
  const my = ++token
  state.value = 'loading'; error.value = ''
  try {
    const all = ofKind('paper'), signed = sign()
    await loadContent(all)
    const seeds = props.papers.map(rowOf).filter((r) => r != null).slice(0, MAX)
    if (!seeds.length) throw new UserError('收藏的論文都不在目前的資料裡，無法推薦。')
    const [, year_from, year_to] = YEAR_RANGES[range.value - 1] ?? []
    const r = await api.recommend(seeds, all.map(rowOf).filter((x) => x != null), { category: cat.value || null, year_from, year_to })
    if (my !== token) return
    res.value = r; ran.value = signed; state.value = 'ready'
  } catch (e) { if (my === token) { state.value = 'error'; error.value = errorText(e) } }
}
onMounted(run)
watch([cat, range], run)
const titles = computed(() => Object.fromEntries((res.value?.seeds ?? []).map((s) => [s.row, s.title])))
</script>
<template>
  <div data-testid="recommend">
    <div class="row bar">
      <select v-model="cat" class="input" aria-label="類別" data-testid="rec-cat"><option value="">不限類別</option><option v-for="c in cats" :key="c" :value="c">{{ c }} {{ nameOf(c) }}</option></select>
      <select v-model.number="range" class="input" aria-label="首次上傳年份" data-testid="rec-year"><option :value="0">不限年份</option><option v-for="(r, i) in YEAR_RANGES" :key="i" :value="i + 1">{{ r[0] }}</option></select>
      <span v-if="stale && state !== 'loading'" class="mute">收藏已變動 <button type="button" class="btn quiet sm" data-testid="rec-again" @click="run">更新推薦</button></span>
      <span v-else-if="into" class="mute">在這裡收藏的論文會一併加入清單「{{ into.name }}」。</span>
    </div>
    <div v-if="state === 'error'" class="panel state"><b>推薦論文載入失敗</b>{{ error }}<div style="margin-top:10px"><button class="btn" @click="run">重試</button></div></div>
    <div v-else-if="!res" class="stack"><div v-for="i in 5" :key="i" class="sk" style="height:78px"></div></div>
    <div v-else :style="{ opacity: state === 'loading' ? 0.55 : 1 }">
      <QueryInspector :query="res.query" purpose="recommend" :context="{ shown: res.results.length }" />
      <div v-if="!res.results.length" class="panel state"><b>沒有結果</b>放寬類別或年份條件再試。</div>
      <div v-else class="list">
        <article v-for="(p, i) in res.results" :key="p.row" class="paper" data-testid="rec-result" :data-row="p.row">
          <div class="paper-in">
            <span class="rank">{{ i + 1 }}</span>
            <div>
              <router-link :to="`/vertical/${p.row}`" class="paper-title">{{ p.title }}</router-link>
              <div class="paper-meta">{{ authorsShort(p.authors) }}・<span class="nb">{{ p.v1 }}</span></div>
              <div class="paper-foot">
                <span v-for="l in p.labels.slice(0, 3)" :key="l" class="chip code" :title="nameOf(l)">{{ l }}</span>
                <ImportanceBadge :importance="p.importance" />
              </div>
              <div class="near mute">接近收藏的「{{ titles[p.near[0].row] }}」・<span class="nb">相似度 {{ p.similarity.toFixed(2) }}</span><template v-if="p.near_count > 1">・<span class="nb">另有 {{ p.near_count - 1 }} 篇收藏也相近</span></template></div>
            </div>
            <SaveButton :item="itemOf(p)" />
          </div>
        </article>
      </div>
    </div>
  </div>
</template>
<style scoped>
.bar { margin-bottom:10px }
.bar .input { width:auto; max-width:240px; padding:5px 9px; font-size:13.5px }
.qi { margin:4px 0 12px }
.near { margin-top:5px }
</style>
