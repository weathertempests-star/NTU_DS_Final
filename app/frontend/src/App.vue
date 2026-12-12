<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { isDark, toggleTheme } from './lib/theme.js'
import { journey, titleOf } from './lib/journey.js'

const route = useRoute()
// 麵包屑：領域 › 年份 › 目前的種子論文
const crumbs = computed(() => {
  const out = []
  const onTimeline = route.path.startsWith('/timeline/')
  const onVertical = route.path.startsWith('/vertical/')
  const cat = onTimeline ? route.params.id : journey.category
  if ((onTimeline || onVertical) && cat) {
    out.push({ text: cat, to: `/timeline/category/${cat}`, cur: onTimeline && !route.query.year })
    const y = onTimeline ? route.query.year : journey.year
    if (y) out.push({ text: `${y} 年`, to: { path: `/timeline/category/${cat}`, query: { year: y } }, cur: onTimeline })
  }
  if (onVertical) out.push({ text: titleOf(route.params.row), cur: true })
  return out
})
</script>
<template>
  <header class="topbar">
    <div class="topbar-in">
      <router-link to="/" class="brand">
        <span class="brand-mark" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round"><path d="M2 8h12M8 3v10"/><circle cx="8" cy="8" r="2.2" fill="#fff" stroke="none"/></svg>
        </span>
        arXiv 研究脈絡探索
      </router-link>
      <nav class="crumbs" aria-label="目前位置" data-testid="crumbs">
        <template v-for="(c, i) in crumbs" :key="i">
          <span class="sep" aria-hidden="true">›</span>
          <span v-if="c.cur" class="cur" :title="c.text">{{ c.text }}</span>
          <router-link v-else :to="c.to" :title="c.text">{{ c.text }}</router-link>
        </template>
      </nav>
      <button class="icon-btn" @click="toggleTheme" :aria-label="isDark ? '切換到淺色' : '切換到深色'" :title="isDark ? '切換到淺色' : '切換到深色'" data-testid="theme-toggle">
        <svg v-if="isDark" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="3"/><path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M3.4 12.6l1-1M11.6 4.4l1-1"/></svg>
        <svg v-else width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M13.5 9.5A5.8 5.8 0 0 1 6.5 2.5a5.8 5.8 0 1 0 7 7z"/></svg>
      </button>
    </div>
  </header>
  <main><router-view :key="$route.path" /></main>
  <footer class="footer">
    資料：arXiv 論文標題向量 2,138,591 筆（384 維）。引用資料來自 OpenAlex；AI 解讀與草稿由 Claude 產生，請核對原文。
  </footer>
</template>
