<script setup>
defineProps({ importance: Object })
</script>
<template>
  <span v-if="importance && importance.percentile != null" class="badge" title="同年同類別被引百分位">
    重要性 前 {{ Math.max(1, Math.round((1 - importance.percentile) * 100)) }}%（被引 {{ importance.cited_by_count }}）
  </span>
  <span v-else class="badge mute">重要性：無資料</span>
</template>
