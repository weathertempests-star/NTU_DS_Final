<template>
  <header class="top"><router-link to="/">arXiv 研究脈絡探索</router-link></header>
  <main><router-view :key="$route.fullPath" /></main>
</template>
