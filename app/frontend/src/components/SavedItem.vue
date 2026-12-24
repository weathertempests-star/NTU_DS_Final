<script setup>
// 收藏頁的一列：論文、作者、類別或搜尋條件，附筆記與所屬清單
import { ref, computed, nextTick, onBeforeUnmount } from 'vue'
import { contentOf, linkOf, listName, setNote, NOTE_MAX } from '../lib/library.js'
import { nameOf } from '../lib/categories.js'
import { num, authorsShort, arxivUrl } from '../lib/format.js'
import SaveButton from './SaveButton.vue'
import ListPicker from './ListPicker.vue'
import CopyBib from './CopyBib.vue'
import ImportanceBadge from './ImportanceBadge.vue'

const props = defineProps({ item: { type: Object, required: true } })
const picked = defineModel('picked', { type: Boolean })
defineEmits(['list']) // 點清單標籤：切到那個清單
const d = computed(() => contentOf(props.item)) // undefined = 還沒載入；null = 資料裡沒有
const to = computed(() => (d.value === null ? null : linkOf(props.item, d.value)))
const draft = ref(null) // 編輯中的筆記；null = 沒在編輯
const box = ref(null)
function edit() { draft.value = props.item.note; nextTick(() => box.value?.focus()) }
async function store() {
  const v = draft.value
  if (v == null) return // 按下儲存後表單移除，失去焦點會再觸發一次
  draft.value = null
  if (v.trim() !== props.item.note && !(await setNote(props.item, v))) draft.value = v // 儲存失敗：留著剛才打的內容
}
// 點到別處或離開這一頁時自動儲存，打到一半的內容不會不見；切到別的視窗（document 沒有焦點）不算
function leave(e) { if (document.hasFocus() && !e.currentTarget.contains(e.relatedTarget)) store() }
onBeforeUnmount(() => { if (draft.value !== null) store() })
const when = computed(() => new Date(props.item.saved_at).toLocaleDateString('sv'))
</script>
<template>
  <article class="paper" :class="{ sel: picked }" data-testid="saved-item" :data-kind="item.kind">
    <div class="paper-in">
      <label class="cb"><input v-model="picked" type="checkbox" :aria-label="`選取「${item.label}」`" /></label>
      <div>
        <component :is="to ? 'router-link' : 'span'" :to="to" class="paper-title" :class="{ name: item.kind !== 'paper' }"><template v-if="item.kind === 'category'"><code>{{ item.label }}</code>{{ ' ' + nameOf(item.key) }}</template><template v-else>{{ item.label }}</template></component>
        <div v-if="d === null" class="paper-meta">目前的資料裡沒有這一筆。</div>
        <template v-else-if="item.kind === 'paper'">
          <div class="paper-meta"><template v-if="d">{{ authorsShort(d.authors) }}・<span class="nb">{{ d.v1 }}</span></template><template v-else>{{ item.key }}</template></div>
          <div class="paper-foot">
            <span v-for="l in d?.labels.slice(0, 3)" :key="l" class="chip code" :title="nameOf(l)">{{ l }}</span>
            <ImportanceBadge v-if="d" :importance="d.importance" />
            <a :href="arxivUrl(item.key)" target="_blank" rel="noopener">arXiv ↗</a>
          </div>
        </template>
        <div v-else-if="item.kind === 'author' && d" class="paper-foot">
          <span class="num">{{ num(d.count) }} 篇・{{ d.first_year }}–{{ d.last_year }}</span>
          <span v-for="l in d.labels" :key="l" class="chip code" :title="nameOf(l)">{{ l }}</span>
        </div>
        <div v-else-if="item.kind === 'category' && d" class="paper-meta num">{{ num(d.count) }} 篇</div>

        <form v-if="draft !== null" class="note-edit" @submit.prevent="store" @focusout="leave">
          <textarea ref="box" v-model="draft" class="input" rows="3" :maxlength="NOTE_MAX" aria-label="筆記" data-testid="note-input" @keydown.ctrl.enter="store" @keydown.meta.enter="store"></textarea>
          <div class="row"><button class="btn sm" type="submit" data-testid="note-save">儲存</button><button class="btn quiet sm" type="button" @mousedown.prevent @click="draft = null">取消</button></div>
        </form>
        <p v-else-if="item.note" class="note" data-testid="note">{{ item.note }}</p>
        <div class="acts">
          <span class="mute num">{{ when }} 收藏</span>
          <button v-if="draft === null" type="button" class="link-btn" data-testid="note-edit" @click="edit">{{ item.note ? '編輯筆記' : '加筆記' }}</button>
          <ListPicker :items="[item]" plain />
          <CopyBib v-if="item.kind === 'paper' && d" :paper="d" plain />
          <button v-for="id in item.lists" :key="id" type="button" class="chip" :title="`只看「${listName(id)}」`" @click="$emit('list', id)">{{ listName(id) }}</button>
        </div>
      </div>
      <SaveButton :item="item" />
    </div>
  </article>
</template>
<style scoped>
.cb { display:grid; place-items:center; width:28px; height:28px; margin:-3px 0 0 -3px; cursor:pointer } .cb input { width:15px; height:15px; margin:0; accent-color:var(--accent) }
.name { font-family:var(--sans); font-size:16px } .name code { font-size:14.5px; font-weight:600 }
.note { margin:8px 0 0; padding:2px 0 2px 12px; border-left:3px solid var(--line-strong); color:var(--ink-2); font-size:14px; white-space:pre-wrap; overflow-wrap:anywhere }
.note-edit { display:flex; flex-direction:column; gap:8px; margin-top:8px }
.note-edit textarea { font-size:14px; resize:vertical }
.acts { display:flex; flex-wrap:wrap; align-items:center; gap:6px 12px; margin-top:8px; font-size:12.5px }
.acts .chip { max-width:180px; padding:2px 8px; overflow:hidden; text-overflow:ellipsis; display:inline-block }
</style>
