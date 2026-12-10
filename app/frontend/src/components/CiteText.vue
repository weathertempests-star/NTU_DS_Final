<script setup>
// 把 AI 文字裡的 [1]、[1, 2]、[3-5] 變成可以點的引用標記
import { computed } from 'vue'
const props = defineProps({ text: String, rows: { type: Array, default: () => [] }, active: [Number, String] })
const emit = defineEmits(['hover', 'pick'])
const parts = computed(() => {
  const out = []
  const re = /\[(\d+(?:\s*[-–,、]\s*\d+)*)\]/g
  let last = 0, m
  const s = props.text || ''
  while ((m = re.exec(s))) {
    if (m.index > last) out.push({ t: s.slice(last, m.index) })
    const ns = []
    for (const seg of m[1].split(/[,、]/)) {
      const r = seg.split(/[-–]/).map((x) => parseInt(x, 10))
      if (r.length === 2 && r[1] >= r[0] && r[1] - r[0] < 30) for (let i = r[0]; i <= r[1]; i++) ns.push(i)
      else ns.push(r[0])
    }
    out.push({ ns })
    last = m.index + m[0].length
  }
  if (last < s.length) out.push({ t: s.slice(last) })
  return out
})
</script>
<template>
  <span><template v-for="(p, i) in parts" :key="i"><template v-if="p.t">{{ p.t }}</template><template v-else><button
    v-for="n in p.ns" :key="n" class="cite" :class="{ on: rows[n - 1] != null && rows[n - 1] === active }" type="button"
    :aria-label="`引用 ${n}`" @mouseenter="emit('hover', rows[n - 1])" @mouseleave="emit('hover', null)" @focus="emit('hover', rows[n - 1])" @blur="emit('hover', null)"
    @click="emit('pick', rows[n - 1])">{{ n }}</button></template></template></span>
</template>
