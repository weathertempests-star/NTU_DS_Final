<script setup>
// 救援碼：註冊、重設密碼、重新產生時顯示一次。沒有寄信功能，忘記密碼只能靠它
import { ref } from 'vue'
import { copyText, download } from '../lib/exporting.js'
const props = defineProps({ code: String, username: String })
const copied = ref('')
const box = ref(null)
async function copy() {
  const ok = await copyText(props.code)
  if (!ok) getSelection().selectAllChildren(box.value) // 瀏覽器不允許（例如不是 https）：幫忙選取，由使用者自己複製
  copied.value = ok ? '已複製' : '已選取，請按 Ctrl+C'
  setTimeout(() => (copied.value = ''), 4000)
}
function saveFile() {
  download(`救援碼-${props.username}.txt`, `研究時間軸探索器\n帳號：${props.username}\n救援碼：${props.code}\n\n忘記密碼時，在登入頁選「忘記密碼」，用這組救援碼重設。用過一次就會換成新的。\n`, 'text/plain')
}
</script>
<template>
  <div class="rc">
    <p>忘記密碼時，用這組救援碼重設。這裡沒有寄信功能，救援碼<b>只顯示這一次</b>，請抄下或存檔。</p>
    <code ref="box" class="code" data-testid="recovery-code">{{ code }}</code>
    <div class="row">
      <button type="button" class="btn quiet sm" @click="copy">{{ copied || '複製' }}</button>
      <button type="button" class="btn quiet sm" @click="saveFile">存成文字檔</button>
    </div>
  </div>
</template>
<style scoped>
.rc { display:flex; flex-direction:column; gap:12px }
.rc p { margin:0; color:var(--ink-2) }
.code { display:block; padding:14px 10px; border:1px solid var(--line-strong); border-radius:var(--radius-sm); background:var(--surface-2); font-size:18px; font-weight:600; letter-spacing:.04em; text-align:center; user-select:all }
@media (max-width:420px) { .code { font-size:15.5px; letter-spacing:0 } }
</style>
