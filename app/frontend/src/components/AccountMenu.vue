<script setup>
// 頂列右側：搜尋論文、收藏、登入（訪客）或帳號選單（已登入）
import { computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorText } from '../api.js'
import { account } from '../lib/account.js'
import { library, switchUser } from '../lib/library.js'
import { notify } from '../lib/notice.js'
import { usePopover } from '../lib/popover.js'

const route = useRoute()
const router = useRouter()
const { open, root, close } = usePopover()
const n = computed(() => library.items.length)
const initial = computed(() => [...(account.user?.display_name ?? '')][0]?.toUpperCase() ?? '')
const onForm = computed(() => ['/login', '/register', '/recover'].includes(route.path))
const login = computed(() => ({ path: '/login', query: onForm.value ? route.query : route.path === '/' ? {} : { next: route.fullPath } }))

watch(() => route.fullPath, () => { open.value = false })

async function logout() {
  open.value = false
  try { await api.logout() } catch (e) { notify('登出失敗：' + errorText(e), { bad: true }); return }
  if (route.meta.auth) await router.push('/')
  await switchUser(null)
  notify('已登出。')
}
</script>
<template>
  <nav class="acct" aria-label="主選單">
    <router-link to="/search" class="lib find" data-testid="nav-search">搜尋論文</router-link>
    <router-link to="/library" class="lib" data-testid="nav-library" :aria-label="`我的收藏，${n} 筆`">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M4 2.2h8v11.6l-4-3-4 3z"/></svg>
      <span class="t">收藏</span><span v-if="n" class="n num" data-testid="library-count">{{ n }}</span>
    </router-link>
    <div v-if="account.user" ref="root" class="menu" @keydown.esc="close">
      <button type="button" class="who" :aria-expanded="open" aria-controls="account-menu" :aria-label="`帳號：${account.user.display_name}`" :title="account.user.display_name" data-testid="account-menu" @click="open = !open">{{ initial }}</button>
      <div v-if="open" id="account-menu" class="pop">
        <div class="id"><b>{{ account.user.display_name }}</b><span class="mute">{{ account.user.username }}</span></div>
        <router-link to="/account" data-testid="menu-account">帳號設定</router-link>
        <button type="button" data-testid="logout" @click="logout">登出</button>
      </div>
    </div>
    <router-link v-else-if="account.ready" :to="login" class="btn quiet sm in" data-testid="nav-login">登入</router-link>
  </nav>
</template>
<style scoped>
.acct { display:flex; align-items:center; gap:10px; margin-left:auto }
.lib { display:inline-flex; align-items:center; gap:6px; height:34px; padding:0 8px; border-radius:var(--radius-sm); color:var(--ink-2); font-size:14px; font-weight:600; white-space:nowrap }
.lib:hover { text-decoration:none; background:var(--surface-2) }
.lib.router-link-active { color:var(--ink); background:var(--surface-2) }
.n { min-width:20px; padding:0 6px; border-radius:10px; background:var(--surface-2); color:var(--ink-2); font-size:12px; line-height:20px; text-align:center }
.lib:hover .n, .lib.router-link-active .n { background:var(--line) }
.in { height:34px; font-size:14px }
.menu { position:relative }
.who { width:34px; height:34px; border:1px solid var(--line-strong); border-radius:50%; background:var(--ink); color:var(--surface); font-weight:700; font-size:14px; line-height:1; padding:0 }
.pop { position:absolute; right:0; top:calc(100% + 8px); z-index:36; min-width:190px; padding:6px 0; background:var(--surface); border:1px solid var(--line-strong); border-radius:var(--radius); box-shadow:var(--shadow-lg) }
.id { display:flex; flex-direction:column; padding:6px 16px 9px; margin-bottom:5px; border-bottom:1px solid var(--line); line-height:1.4; overflow-wrap:anywhere }
.pop > a, .pop > button { display:block; width:100%; padding:7px 16px; border:0; background:none; color:var(--ink); font-size:14px; text-align:left }
.pop > a:hover, .pop > button:hover { background:var(--surface-2); text-decoration:none }
@media (max-width:900px) { .acct { gap:6px } .find { display:none } }
@media (max-width:700px) { .t { display:none } }
</style>
