<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import SearchBox from './components/SearchBox.vue'
import AccountMenu from './components/AccountMenu.vue'
import NoticeBar from './components/NoticeBar.vue'
import { isDark, toggleTheme } from './lib/theme.js'
import { journey, titleOf } from './lib/journey.js'
import { startLibrary } from './lib/library.js'

startLibrary()
const route = useRoute()
// 首頁與搜尋頁自己就有搜尋框，登入相關頁面不需要，頂列都不放
const showSearch = computed(() => route.path !== '/' && route.path !== '/search' && !route.meta.plain)
// 目前位置：類別或作者 › 年份 › 種子論文
const crumbs = computed(() => {
  const out = []
  const onTimeline = route.path.startsWith('/timeline/')
  const onVertical = route.path.startsWith('/vertical/')
  if (!onTimeline && !onVertical) return out
  out.push({ text: '首頁', to: '/' })
  const same = journey.entity && journey.entity.type === route.params.type && journey.entity.id === route.params.id
  const ent = onTimeline ? (same ? journey.entity : { type: route.params.type, id: route.params.id, label: route.params.type === 'category' ? route.params.id : '作者' }) : journey.entity
  if (ent) {
    const to = `/timeline/${ent.type}/${ent.id}`
    out.push({ text: ent.label, to, cur: onTimeline && !route.query.year })
    const y = onTimeline ? route.query.year : journey.year
    if (y) out.push({ text: `${y} 年`, to: { path: to, query: { year: y } }, cur: onTimeline })
  }
  if (onVertical) out.push({ text: titleOf(route.params.row), cur: true })
  return out
})
</script>
<template>
  <header class="topbar">
    <div class="topbar-in">
      <router-link to="/" class="brand" title="回首頁">
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M2 12h20" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
          <circle cx="5.5" cy="12" r="2.6" fill="var(--past)" /><circle cx="18.5" cy="12" r="2.6" fill="var(--next)" />
          <circle cx="12" cy="12" r="4" fill="currentColor" />
        </svg>
        <span class="brand-name">研究時間軸探索器</span>
      </router-link>
      <SearchBox v-if="showSearch" />
      <AccountMenu />
      <button class="icon-btn" @click="toggleTheme" :aria-label="isDark ? '淺色模式' : '深色模式'" :title="isDark ? '淺色模式' : '深色模式'" data-testid="theme-toggle">
        <svg v-if="isDark" aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="3"/><path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M3.4 12.6l1-1M11.6 4.4l1-1"/></svg>
        <svg v-else aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M13.5 9.5A5.8 5.8 0 0 1 6.5 2.5a5.8 5.8 0 1 0 7 7z"/></svg>
      </button>
    </div>
  </header>
  <main>
    <nav v-if="crumbs.length" class="crumbs" aria-label="目前位置" data-testid="crumbs">
      <template v-for="(c, i) in crumbs" :key="i">
        <span v-if="i" class="sep" aria-hidden="true">›</span>
        <span v-if="c.cur" class="cur" :title="c.text">{{ c.text }}</span>
        <router-link v-else :to="c.to" :title="c.text">{{ c.text }}</router-link>
      </template>
    </nav>
    <router-view :key="$route.meta.key ?? $route.path" />
  </main>
  <NoticeBar />
</template>
