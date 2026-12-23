// 路由：首頁、時間軸（類別或作者）、前後研究、論文搜尋
import { createRouter, createWebHistory } from 'vue-router'
import Home from './views/Home.vue'
import Timeline from './views/Timeline.vue'
import Vertical from './views/Vertical.vue'
import Search from './views/Search.vue'

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Home },
    { path: '/timeline/:type(category|author)/:id', component: Timeline, props: true },
    { path: '/vertical/:row', component: Vertical, props: true },
    { path: '/search', component: Search },
  ],
})
