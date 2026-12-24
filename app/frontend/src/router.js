// 路由：首頁、時間軸（類別或作者）、前後研究、論文搜尋、收藏、登入與帳號設定
// meta.title：分頁標題（時間軸與前後研究的標題要等資料載入，由頁面自己設）；plain：頂列不放搜尋框；auth：要登入才能看；key：同一個 key 的網址共用同一個頁面元件
import { createRouter, createWebHistory } from 'vue-router'
import { account, loadMe } from './lib/account.js'
import { setTitle } from './lib/title.js'
import { notice, dismiss } from './lib/notice.js'
import { leaveJourney } from './lib/journey.js'
import Home from './views/Home.vue'
import Timeline from './views/Timeline.vue'
import Vertical from './views/Vertical.vue'
import Search from './views/Search.vue'

const Login = () => import('./views/Login.vue')
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Home, meta: { title: '' } },
    { path: '/timeline/:type(category|author)/:id', component: Timeline, props: true },
    { path: '/vertical/:row', component: Vertical, props: true },
    { path: '/search', component: Search, meta: { title: '搜尋論文' } },
    { path: '/library', component: () => import('./views/Library.vue'), meta: { title: '我的收藏' } },
    { path: '/login', component: Login, props: { mode: 'login' }, meta: { title: '登入', plain: true, key: 'login' } },
    { path: '/register', component: Login, props: { mode: 'register' }, meta: { title: '註冊', plain: true, key: 'login' } },
    { path: '/recover', component: Login, props: { mode: 'recover' }, meta: { title: '重設密碼', plain: true, key: 'login' } },
    { path: '/account', component: () => import('./views/Account.vue'), meta: { title: '帳號設定', auth: true } },
    { path: '/:path(.*)*', component: () => import('./views/NotFound.vue'), meta: { title: '找不到頁面' } },
  ],
})
router.beforeEach(async (to) => {
  if (!to.meta.auth) return
  await loadMe()
  if (!account.user) return { path: '/login', query: { next: to.fullPath } }
})
router.afterEach((to) => {
  if (to.meta.title != null) setTitle(to.meta.title)
  if (!/^\/(timeline|vertical)\//.test(to.path)) leaveJourney() // 從搜尋或收藏點進論文時，不要接在先前看過的時間軸後面
  if (to.meta.plain && notice.action?.to) dismiss() // 已經到登入頁，「登入」的提示就不必留著
})
export default router
