<script setup>
// 把一筆或多筆收藏加入清單，也可以直接新增清單
import { ref, computed } from 'vue'
import { errorText } from '../api.js'
import { library, assign, createList } from '../lib/library.js'
import { usePopover } from '../lib/popover.js'
const props = defineProps({ items: { type: Array, required: true }, text: { type: String, default: '加入清單' }, up: Boolean, plain: Boolean }) // up：選單往上開（放在畫面底部時）；plain：文字按鈕
const { open, root, close } = usePopover()
const name = ref('')
const error = ref('')
const busy = ref(false)
const count = (id) => props.items.filter((i) => i.lists.includes(id)).length
const rows = computed(() => library.lists.map((l) => ({ ...l, n: count(l.id) })))
async function add() {
  if (busy.value) return
  error.value = ''; busy.value = true
  try { const l = await createList(name.value); name.value = ''; await assign(l.id, props.items, true) } catch (e) { error.value = errorText(e) }
  busy.value = false
}
</script>
<template>
  <span ref="root" class="lp" @keydown.esc.stop="close">
    <button type="button" :class="plain ? 'link-btn' : 'btn quiet sm'" :aria-expanded="open" data-testid="list-picker" @click="open = !open">{{ text }}</button>
    <span v-if="open" class="menu" :class="{ up }" role="group" aria-label="加入清單">
      <label v-for="l in rows" :key="l.id"><input type="checkbox" :checked="l.n === items.length" :indeterminate="l.n > 0 && l.n < items.length" @change="assign(l.id, items, $event.target.checked)" /><span>{{ l.name }}</span></label>
      <form @submit.prevent="add">
        <input v-model="name" class="input" maxlength="60" :class="{ bad: error }" placeholder="新清單名稱" aria-label="新清單名稱" data-testid="new-list-name" />
        <button class="btn sm" type="submit" :disabled="busy || !name.trim()" data-testid="new-list-go">新增</button>
      </form>
      <span v-if="error" class="bad-text small" role="alert">{{ error }}</span>
    </span>
  </span>
</template>
<style scoped>
.lp { position:relative; display:inline-block }
.menu { position:absolute; right:0; top:calc(100% + 6px); z-index:25; width:250px; max-height:320px; overflow:auto; display:flex; flex-direction:column; gap:2px; padding:8px; background:var(--surface); color:var(--ink); border:1px solid var(--line-strong); border-radius:var(--radius); box-shadow:var(--shadow-lg); font-size:14px; text-align:left }
.menu.up { top:auto; bottom:calc(100% + 14px) }
label { display:flex; align-items:center; gap:9px; padding:5px 8px; border-radius:var(--radius-sm); cursor:pointer }
label:hover { background:var(--surface-2) }
label span { overflow-wrap:anywhere; min-width:0 }
label input { width:15px; height:15px; margin:0; accent-color:var(--accent); flex:none }
form { display:flex; gap:6px; padding:6px 0 0 }
label + form { border-top:1px solid var(--line); margin-top:4px; padding-top:8px }
form .input { padding:5px 9px; font-size:13.5px; min-width:0 }
.bad-text { padding:2px 4px }
</style>
