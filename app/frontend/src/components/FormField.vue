<script setup>
// 表單欄位：標籤、輸入框、說明與錯誤訊息（錯誤以 aria-describedby 連到輸入框）；密碼欄附「顯示」切換
import { ref, computed } from 'vue'
defineOptions({ inheritAttrs: false })
const props = defineProps({ id: { type: String, required: true }, label: String, type: { type: String, default: 'text' }, hint: String, error: String })
const model = defineModel({ type: String })
const shown = ref(false)
const kind = computed(() => (props.type === 'password' && shown.value ? 'text' : props.type))
const described = computed(() => (props.error ? `${props.id}-err` : props.hint ? `${props.id}-hint` : undefined))
</script>
<template>
  <div class="field">
    <label :for="id">{{ label }}</label>
    <div class="box">
      <input :id="id" v-model="model" class="input" :class="{ bad: error, pw: type === 'password' }" :type="kind" :aria-invalid="!!error" :aria-describedby="described"
             autocapitalize="none" spellcheck="false" v-bind="$attrs" />
      <button v-if="type === 'password'" type="button" class="eye" :aria-pressed="shown" :aria-label="`顯示${label}`" @click="shown = !shown">{{ shown ? '隱藏' : '顯示' }}</button>
    </div>
    <div v-if="error" :id="`${id}-err`" class="bad-text small" :data-testid="`${id}-err`">{{ error }}</div>
    <div v-else-if="hint" :id="`${id}-hint`" class="mute small">{{ hint }}</div>
  </div>
</template>
<style scoped>
.field { display:flex; flex-direction:column; gap:5px }
label { font-size:14px; font-weight:600 }
.box { position:relative }
.pw { padding-right:58px }
.eye { position:absolute; right:4px; top:4px; bottom:4px; padding:0 10px; border:0; background:none; color:var(--ink-2); font-size:13px; font-weight:600; border-radius:4px }
.eye:hover { background:var(--surface-2) }
</style>
