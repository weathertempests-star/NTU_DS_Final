// 路由：入口、類別時間軸、垂直檢索、文字搜尋
import { createRouter, createWebHistory } from 'vue-router'
import Home from './views/Home.vue'
import Timeline from './views/Timeline.vue'
import Vertical from './views/Vertical.vue'
import Search from './views/Search.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Home },
    { path: '/timeline/category/:id', component: Timeline, props: true },
    { path: '/vertical/:row', component: Vertical, props: true },
    { path: '/search', component: Search },
  ],
})
