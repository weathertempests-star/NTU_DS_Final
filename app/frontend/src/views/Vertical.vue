<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api.js'
import QueryInspector from '../components/QueryInspector.vue'
import ImportanceBadge from '../components/ImportanceBadge.vue'

const props = defineProps({ row: String })
const route = useRoute()
const router = useRouter()
const data = ref(null)
const scope = ref('all')
const order = ref('vector') // vector | llm
const rel = ref({}) // row -> {relation, reason}
const llmOk = ref(true)
const picked = ref([])
const draft = ref(null)
const draftMsg = ref('')
const error = ref('')

// 麵包屑存在 query 以便重新整理後仍在
const trail = computed(() => (route.query.trail ? String(route.query.trail).split(',') : []))
const REL = { method_precursor: '方法前身', same_problem: '同問題不同方法', extension: '延伸／應用', lexical_only: '僅字面相似' }

async function load() {
  error.value = ''; rel.value = {}; picked.value = []; draft.value = null; order.value = 'vector'
  try {
    data.value = await api.vertical(Number(props.row), scope.value, scope.value === 'category' ? (data.value?.seed.labels[0] ?? null) : null)
  } catch (e) { error.value = '載入失敗' }
}
async function setOrder(o) {
  order.value = o
  if (o === 'llm' && !Object.keys(rel.value).length) {
    const rows = [...data.value.before.results, ...data.value.after.results].map((r) => r.row)
    try {
      const r = await api.relations(data.value.seed.row, rows)
      rel.value = Object.fromEntries(r.results.map((x) => [x.row, x]))
    } catch (e) {
      if (e.status === 503) llmOk.value = false
      order.value = 'vector'
    }
  }
}
const RANK = { method_precursor: 0, same_problem: 1, extension: 2, lexical_only: 3 }
function ordered(list) {
  if (order.value !== 'llm') return list
  return [...list].sort((a, b) => (RANK[rel.value[a.row]?.relation] ?? 4) - (RANK[rel.value[b.row]?.relation] ?? 4))
}
function badges(r) {
  const e = r.evidence || {}
  const out = []
  if (e.cited_by_seed) out.push('被種子引用')
  if (e.cites_seed) out.push('引用了種子')
  if (!out.length) out.push('僅標題相似')
  return out
}
function reseed(r) {
  const t = [...trail.value, props.row, ''].filter(Boolean).slice(-8).join(',')
  router.push({ path: `/vertical/${r.row}`, query: { trail: t } })
}
async function makeDraft() {
  draftMsg.value = ''
  try { draft.value = await api.relatedWork(data.value.seed.row, picked.value) }
  catch (e) { draftMsg.value = e.status === 503 ? 'AI 服務目前不可用。' : '產生失敗。' }
}
watch(scope, load)
onMounted(load)
</script>
<template>
  <nav class="mute" data-testid="breadcrumb">
    <span v-for="t in trail" :key="t"><router-link :to="`/vertical/${t}`">{{ t }}</router-link> › </span>
    <span>目前：{{ row }}</span>
  </nav>
  <div class="mute">{{ error }}</div>
  <template v-if="data">
    <div class="card" data-testid="seed">
      <h2>{{ data.seed.title }}</h2>
      <div class="mute">{{ data.seed.authors }} · {{ data.seed.v1 }} · {{ data.seed.arxiv_id }}</div>
      <p>{{ data.seed.abstract }}</p>
      <ImportanceBadge :importance="data.seed.importance" />
    </div>
    <div class="row">
      <label>範圍：
        <select v-model="scope" data-testid="scope">
          <option value="all">全 arXiv</option>
          <option value="category">同類別</option>
        </select>
      </label>
      <span>排序：</span>
      <button :class="{ ghost: order !== 'vector' }" @click="setOrder('vector')" data-testid="order-vector">向量排序</button>
      <button v-if="llmOk" :class="{ ghost: order !== 'llm' }" @click="setOrder('llm')" data-testid="order-llm">LLM 判斷排序</button>
    </div>
    <div class="cols">
      <section v-for="col in [['前人研究', 'before'], ['後續發展', 'after']]" :key="col[1]" :data-testid="`col-${col[1]}`">
        <h3>{{ col[0] }}</h3>
        <div v-for="r in ordered(data[col[1]].results)" :key="r.row" class="card"
             :class="{ dim: order === 'llm' && rel[r.row]?.relation === 'lexical_only' }" data-testid="result">
          <div class="row">
            <input type="checkbox" :value="r.row" v-model="picked" :data-testid="`pick-${r.row}`" />
            <a href="#" @click.prevent="reseed(r)"><b>{{ r.title }}</b></a>
          </div>
          <div class="mute">{{ r.authors }} · {{ r.v1 }}</div>
          <span class="badge">相似度 {{ r.similarity.toFixed(2) }}</span>
          <span v-for="b in badges(r)" :key="b" class="badge" :class="{ mute: b === '僅標題相似' }">{{ b }}</span>
          <ImportanceBadge :importance="r.importance" />
          <div v-if="order === 'llm' && rel[r.row]" class="mute">
            <span class="badge warn">{{ REL[rel[r.row].relation] }}</span>{{ rel[r.row].reason }}
          </div>
        </div>
        <QueryInspector :query="data[col[1]].query" />
      </section>
    </div>
    <div v-if="llmOk" class="card ai">
      <div class="row">
        <button :disabled="!picked.length" @click="makeDraft" data-testid="draft-go">產生 related work 草稿</button>
        <span class="mute">已勾選 {{ picked.length }} 篇</span>
        <span class="badge warn">AI 生成，請核對原文</span>
      </div>
      <div class="mute">{{ draftMsg }}</div>
      <div v-if="draft" data-testid="draft">
        <p>{{ draft.paragraph }}</p>
        <ol style="list-style:none;padding-left:0"><li v-for="r in draft.references" :key="r.n">[{{ r.n }}] {{ r.citation }}</li></ol>
      </div>
    </div>
  </template>
</template>
