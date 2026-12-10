<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api.js'

const router = useRouter()
const q = ref('')
const cats = ref([])
const nl = ref('')
const llmOk = ref(true)
const nlMsg = ref('')

let seq = 0 // 丟棄過期回應，避免清單閃動
async function search() {
  const my = ++seq
  const r = await api.categories(q.value)
  if (my === seq) cats.value = r
}
async function parse() {
  nlMsg.value = ''
  try {
    const r = await api.parseQuery(nl.value)
    if (r.entity_type === 'category' && r.entity_id) router.push(`/timeline/category/${r.entity_id}`)
    else nlMsg.value = '目前只支援類別查詢'
  } catch (e) {
    if (e.status === 503) llmOk.value = false
    else nlMsg.value = '解析失敗'
  }
}
onMounted(search)
</script>
<template>
  <h1>從一個領域開始</h1>
  <div class="card">
    <h3>搜尋類別</h3>
    <div class="row">
      <input type="text" v-model="q" placeholder="例如 cs.CL" data-testid="cat-input" @input="search" />
    </div>
    <ul data-testid="cat-list">
      <li v-for="c in cats" :key="c.label">
        <router-link :to="`/timeline/category/${c.label}`">{{ c.label }}</router-link>
        <span class="mute">　{{ c.count }} 篇</span>
      </li>
    </ul>
  </div>
  <div v-if="llmOk" class="card" data-testid="nl-box">
    <h3>用自然語言描述</h3>
    <div class="row">
      <input type="text" v-model="nl" placeholder="例如：2018 到 2022 年自然語言處理的轉變" data-testid="nl-input" />
      <button @click="parse" data-testid="nl-go">解析並前往</button>
    </div>
    <div class="mute">{{ nlMsg }}</div>
  </div>
</template>
