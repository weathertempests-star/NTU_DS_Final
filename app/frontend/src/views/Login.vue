<script setup>
// 登入、註冊、用救援碼重設密碼（同一個版面，三個網址）。登入後回到 ?next= 的頁面；不登入也能繼續使用。
import { ref, reactive, computed, watch, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorText } from '../api.js'
import { account, loadMe, safeNext } from '../lib/account.js'
import { guestCount, switchUser, mergeGuest, mergeText } from '../lib/library.js'
import { notify } from '../lib/notice.js'
import FormField from '../components/FormField.vue'
import RecoveryCode from '../components/RecoveryCode.vue'

const props = defineProps({ mode: String }) // login | register | recover
const route = useRoute()
const router = useRouter()
const next = computed(() => safeNext(route.query.next))
const TEXT = {
  login: { title: '登入', go: '登入', busy: '登入中' },
  register: { title: '註冊帳號', go: '註冊', busy: '註冊中' },
  recover: { title: '重設密碼', go: '重設密碼', busy: '重設中' },
}
const f = reactive({ username: '', display_name: '', password: '', recovery_code: '', remember: false, merge: true })
const errors = reactive({}) // 欄位 → 訊息；'' 是整張表單的訊息
const busy = ref(false)
const code = ref('') // 有值時顯示救援碼，按「繼續」才離開
const form = ref(null)
const merging = ref(guestCount.value) // 送出後數字會歸零，畫面上保持原本的筆數

onMounted(enter)
watch(() => props.mode, enter) // 切換登入、註冊、重設密碼時留下已輸入的帳號
watch(() => account.user, (u) => { if (u && !busy.value && !code.value) router.replace(next.value) }) // 在別的分頁登入，或後端起來後查到原本就登入
async function enter() {
  clearErrors()
  f.password = ''
  await loadMe()
  if (account.user && !code.value) return router.replace(next.value)
  await nextTick()
  const inputs = [...(form.value?.querySelectorAll('input.input') ?? [])]
  ;(inputs.find((i) => !i.value) ?? inputs[0])?.focus()
}
const clearErrors = () => { for (const k in errors) delete errors[k] }
function fail(e) {
  // 後端用 new_password 指重設時的新密碼，畫面上是同一個密碼欄
  errors[e.field === 'new_password' ? 'password' : e.field ?? ''] = errorText(e)
  nextTick(() => form.value?.querySelector('[aria-invalid="true"]')?.focus())
}
// 後端一次只回報一個錯誤；常見的規則先在這裡檢查，才能一次標出全部欄位（規則見 accounts/users.py）
function check() {
  const name = f.username.normalize('NFKC').trim()
  if (!name) errors.username = '請輸入帳號。'
  else if (props.mode === 'register' && !/^[A-Za-z0-9][A-Za-z0-9_.-]{2,29}$/.test(name)) errors.username = '帳號要 3–30 個字元，只能用英文字母、數字、底線、連字號與句點，且以字母或數字開頭。'
  if (props.mode === 'recover' && !f.recovery_code.trim()) errors.recovery_code = '請輸入救援碼。'
  if (!f.password) errors.password = props.mode === 'recover' ? '請輸入新密碼。' : '請輸入密碼。'
  else if (props.mode !== 'login' && f.password.length < 8) errors.password = '密碼至少 8 個字元。'
  if (Object.keys(errors).length) nextTick(() => form.value?.querySelector('[aria-invalid="true"]')?.focus())
  return !Object.keys(errors).length
}
async function submit() {
  clearErrors()
  if (busy.value || !check()) return
  busy.value = true
  const { username, password, remember } = f
  try {
    const r = props.mode === 'login' ? await api.login({ username, password, remember })
      : props.mode === 'register' ? await api.register({ username, password, remember, display_name: f.display_name })
      : await api.recover({ username, recovery_code: f.recovery_code, new_password: password })
    await switchUser(r.user)
    if (guestCount.value && f.merge) {
      try { notify(mergeText(await mergeGuest())) }
      catch (e) { notify('訪客收藏沒有加入帳號：' + errorText(e), { bad: true, action: { label: '查看收藏', to: '/library' } }) }
    }
    if (r.recovery_code) code.value = r.recovery_code
    else router.replace(next.value)
  } catch (e) { fail(e) }
  busy.value = false
}
const other = (path) => ({ path, query: route.query.next ? { next: route.query.next } : {} })
</script>
<template>
  <section v-if="code" class="panel login" data-testid="recovery-panel">
    <h1>{{ mode === 'register' ? '帳號已建立' : '密碼已重設' }}</h1>
    <p v-if="mode === 'recover'" class="mute">舊的救援碼已失效，其他裝置也已登出。以下是新的救援碼。</p>
    <RecoveryCode :code="code" :username="account.user?.username" />
    <button type="button" class="btn wide" data-testid="recovery-done" @click="router.replace(next)">已保存，繼續</button>
  </section>
  <section v-else class="panel login">
    <h1>{{ TEXT[mode].title }}</h1>
    <p v-if="mode === 'recover'" class="mute">用註冊時拿到的救援碼設定新密碼，其他裝置會一併登出。</p>
    <p v-else class="mute">登入後，收藏會存在帳號，換瀏覽器或裝置也看得到。</p>
    <form ref="form" novalidate @submit.prevent="submit">
      <div v-if="errors['']" class="alert" role="alert" data-testid="form-error">{{ errors[''] }}</div>
      <FormField id="username" v-model="f.username" label="帳號" autocomplete="username" maxlength="60" :error="errors.username"
                 :hint="mode === 'register' ? '3–30 個字元：英文字母、數字、底線、連字號、句點。' : undefined" />
      <FormField v-if="mode === 'register'" id="display_name" v-model="f.display_name" label="顯示名稱（選填）" autocomplete="nickname" maxlength="60" :error="errors.display_name" />
      <FormField v-if="mode === 'recover'" id="recovery_code" v-model="f.recovery_code" label="救援碼" autocomplete="off" placeholder="XXXX-XXXX-XXXX-XXXX" maxlength="60" :error="errors.recovery_code" />
      <FormField id="password" v-model="f.password" type="password" :label="mode === 'recover' ? '新密碼' : '密碼'" :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
                 maxlength="200" :error="errors.password" :hint="mode === 'login' ? undefined : '至少 8 個字元。'" />
      <label v-if="mode !== 'recover'" class="check"><input v-model="f.remember" type="checkbox" data-testid="remember" /> 在這台裝置保持登入 30 天</label>
      <label v-if="merging" class="check"><input v-model="f.merge" type="checkbox" data-testid="merge" /> 把這個瀏覽器的 {{ merging }} 筆收藏加入帳號</label>
      <button type="submit" class="btn wide" :disabled="busy" data-testid="submit">{{ busy ? TEXT[mode].busy : TEXT[mode].go }}<span v-if="busy" class="dots"></span></button>
    </form>
    <div class="links">
      <router-link v-if="mode === 'login'" :to="other('/register')" data-testid="to-register">註冊帳號</router-link>
      <router-link v-else :to="other('/login')" data-testid="to-login">已有帳號，登入</router-link>
      <router-link v-if="mode === 'login'" :to="other('/recover')" data-testid="to-recover">忘記密碼</router-link>
    </div>
    <router-link :to="next === '/account' ? '/' : next" class="guest" data-testid="stay-guest">不登入，繼續使用</router-link>
  </section>
</template>
<style scoped>
.login { max-width:420px; margin:28px auto 0; padding:26px 28px 22px }
.login h1 { font-size:24px }
.login > .mute { margin:6px 0 0; font-size:14px }
form { display:flex; flex-direction:column; gap:16px; margin-top:18px }
.rc { margin-top:12px }
.wide { width:100%; justify-content:center; padding:10px 14px; font-size:15px }
.rc + .wide { margin-top:18px }
.check { display:flex; align-items:center; gap:8px; min-height:24px; font-size:14px; color:var(--ink-2); cursor:pointer }
.check input { width:16px; height:16px; margin:0; accent-color:var(--accent); flex:none }
.alert { padding:9px 12px; border:1px solid var(--bad); border-radius:var(--radius-sm); color:var(--bad); font-size:14px }
.links { display:flex; justify-content:space-between; gap:12px; margin-top:12px; font-size:14px; font-weight:600 } .links a { padding:4px 0 }
.guest { display:block; margin-top:12px; padding-top:14px; border-top:1px solid var(--line); text-align:center; font-size:14px; color:var(--ink-2) }
</style>
