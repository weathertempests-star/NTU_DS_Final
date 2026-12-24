<script setup>
// 搜尋框裡的「AI 解析」：把一句描述解析成類別與年份（POST /llm/parse-query，使用者按了才呼叫）
import { AI } from '../lib/llm.js'
defineProps({
  text: String, // 按鈕上顯示的文字
  state: String, // idle | loading | error（暫時失敗，可重試）| unsupported
  first: Boolean, // 排在建議清單的最前面
})
defineEmits(['go'])
</script>
<template>
  <div class="nl" :class="{ first }" data-testid="nl-box">
    <button class="btn quiet sm" type="button" :disabled="state === 'loading'" data-testid="nl-go" @click="$emit('go')">
      <span v-if="state === 'loading'">解析中<span class="dots"></span></span>
      <span v-else-if="state === 'error'">重試</span>
      <span v-else>AI 解析「{{ text }}」</span>
    </button>
    <span v-if="state === 'error'" class="m" data-testid="nl-retry">{{ AI.failed }}，請重試或直接選類別。</span>
    <span v-else-if="state === 'unsupported'" class="m">解析不到類別或年份，請直接選類別。</span>
    <span v-else-if="first" class="m">找出類別與年份，開啟時間軸</span>
  </div>
</template>
<style scoped>
.nl { display:flex; align-items:center; gap:4px 10px; flex-wrap:wrap; padding:9px 16px 5px; border-top:1px solid var(--line); margin-top:5px }
.nl.first { margin:0 0 5px; padding:8px 16px; border-top:0; border-bottom:1px solid var(--line) }
.m { color:var(--mute); font-size:12.5px }
</style>
