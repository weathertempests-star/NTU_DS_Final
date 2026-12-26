<script setup>
// 帳號設定：顯示名稱、密碼、救援碼、登入中的裝置、刪除帳號。未登入時路由會先導到登入頁
import { ref, reactive, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, errorText } from '../api.js'
import { account } from '../lib/account.js'
import { library, switchUser } from '../lib/library.js'
import { notify } from '../lib/notice.js'
import FormField from '../components/FormField.vue'
import RecoveryCode from '../components/RecoveryCode.vue'

const router = useRouter()
watch(() => account.user, (u) => { if (!u) router.replace({ path: '/login', query: { next: '/account' } }) }) // 在別的分頁登出，或登入過期
const day = (ms) => new Date(ms).toLocaleDateString('sv')
const minute = (ms) => new Date(ms).toLocaleString('sv').slice(0, 16)

// 每個表單各自的內容、錯誤與狀態；send 失敗時把訊息放到出錯的欄位，沒有對應欄位的放在表單最下面
const makeForm = (v) => reactive({ v: { ...v }, errors: {}, busy: false })
async function submit(form, send) {
  if (form.busy) return
  form.busy = true; form.errors = {}
  try { await send(form.v) } catch (e) {
    if (e.status === 401) { await switchUser(null); notify('登入已過期，請重新登入。', { bad: true }); return }
    form.errors = { [e.field in form.v ? e.field : '']: errorText(e) }
  } finally { form.busy = false }
}

const profile = makeForm({ display_name: account.user.display_name })
const saveName = () => submit(profile, async (v) => { account.user = (await api.updateProfile(v.display_name)).user; v.display_name = account.user.display_name; notify('已儲存顯示名稱。') })

const pw = makeForm({ current_password: '', new_password: '' })
const changePw = () => submit(pw, async (v) => {
  const r = await api.changePassword(v.current_password, v.new_password)
  Object.assign(v, { current_password: '', new_password: '' })
  notify(r.signed_out ? `密碼已變更，其他 ${r.signed_out} 個裝置已登出。` : '密碼已變更。')
  loadSessions()
})

const rc = makeForm({ password: '' })
const code = ref('')
const renew = () => submit(rc, async (v) => { code.value = (await api.renewRecoveryCode(v.password)).recovery_code; v.password = '' })

const sessions = ref(null)
const sessionError = ref('')
// 登入已過期：換回訪客狀態並說明，回傳 true
async function signedOut(e) {
  if (e.status !== 401) return false
  await switchUser(null)
  notify('登入已過期，請重新登入。', { bad: true })
  return true
}
async function loadSessions() {
  sessionError.value = ''
  try { sessions.value = await api.sessions() } catch (e) { if (!(await signedOut(e))) sessionError.value = errorText(e) }
}
async function revoke(s) {
  try { if (s) await api.revokeSession(s.id); else await api.revokeOthers(); notify(s ? `已登出「${s.device}」。` : '已登出其他裝置。') } catch (e) {
    if (await signedOut(e)) return
    notify('登出失敗：' + errorText(e), { bad: true })
  }
  loadSessions()
}
onMounted(loadSessions)

const del = makeForm({ password: '' })
const deleting = ref(false)
const remove = () => submit(del, async (v) => { await api.deleteAccount(v.password); await router.replace('/'); await switchUser(null); notify('帳號已刪除。') })
</script>
<template>
  <div v-if="account.user" class="acc">
    <h1>帳號設定</h1>
    <p class="mute">帳號 <b>{{ account.user.username }}</b>・{{ day(account.user.created_at) }} 建立・<router-link to="/library">{{ library.items.length }} 筆收藏</router-link></p>

    <section class="panel">
      <h2>個人資料</h2>
      <form @submit.prevent="saveName">
        <FormField id="display_name" v-model="profile.v.display_name" label="顯示名稱" autocomplete="nickname" maxlength="60" :error="profile.errors.display_name ?? profile.errors['']" />
        <button class="btn" type="submit" :disabled="profile.busy || profile.v.display_name.trim() === account.user.display_name" data-testid="save-name">儲存</button>
      </form>
    </section>

    <section class="panel">
      <h2>變更密碼</h2>
      <p class="mute">變更後，其他裝置會登出。</p>
      <form @submit.prevent="changePw">
        <input type="text" :value="account.user.username" autocomplete="username" hidden />
        <FormField id="current_password" v-model="pw.v.current_password" type="password" label="目前的密碼" autocomplete="current-password" maxlength="200" :error="pw.errors.current_password" />
        <FormField id="new_password" v-model="pw.v.new_password" type="password" label="新密碼" autocomplete="new-password" maxlength="200" hint="至少 8 個字元。" :error="pw.errors.new_password" />
        <div v-if="pw.errors['']" class="bad-text small" role="alert">{{ pw.errors[''] }}</div>
        <button class="btn" type="submit" :disabled="pw.busy || !pw.v.current_password || !pw.v.new_password" data-testid="save-password">變更密碼</button>
      </form>
    </section>

    <section class="panel">
      <h2>救援碼</h2>
      <RecoveryCode v-if="code" :code="code" :username="account.user.username" />
      <template v-else>
        <p class="mute">忘記密碼時要靠救援碼重設。救援碼遺失的話，在這裡產生新的，舊的會失效。</p>
        <form @submit.prevent="renew">
          <FormField id="rc_password" v-model="rc.v.password" type="password" label="目前的密碼" autocomplete="current-password" maxlength="200" :error="rc.errors.password ?? rc.errors['']" />
          <button class="btn" type="submit" :disabled="rc.busy || !rc.v.password" data-testid="renew-code">產生新救援碼</button>
        </form>
      </template>
    </section>

    <section class="panel">
      <div class="spread"><h2>登入中的裝置</h2><button v-if="sessions?.length > 1" type="button" class="btn quiet sm" data-testid="revoke-others" @click="revoke(null)">登出其他裝置</button></div>
      <div v-if="sessionError" class="mute">載入失敗：{{ sessionError }} <button class="btn quiet sm" type="button" @click="loadSessions">重試</button></div>
      <div v-else-if="!sessions" class="sk" style="height:46px;margin-top:10px"></div>
      <ul v-else class="devs" data-testid="sessions">
        <li v-for="s in sessions" :key="s.id">
          <div><b>{{ s.device }}</b><span v-if="s.current" class="chip good">這個裝置</span><div class="mute num">{{ minute(s.created_at) }} 登入・最近使用 {{ minute(s.last_seen_at) }}<template v-if="s.remember">・保持登入</template></div></div>
          <button v-if="!s.current" type="button" class="btn quiet sm" :aria-label="`登出 ${s.device}`" @click="revoke(s)">登出</button>
        </li>
      </ul>
    </section>

    <section class="panel">
      <h2>刪除帳號</h2>
      <p class="mute">會刪除帳號與全部收藏、清單、筆記，無法復原。要保留的話，先到<router-link to="/library">我的收藏</router-link>匯出。</p>
      <button v-if="!deleting" type="button" class="btn quiet danger" data-testid="delete-open" @click="deleting = true">刪除帳號</button>
      <form v-else @submit.prevent="remove">
        <FormField id="del_password" v-model="del.v.password" type="password" label="輸入密碼以確認" autocomplete="current-password" maxlength="200" :error="del.errors.password ?? del.errors['']" />
        <div class="row"><button class="btn solid-danger" type="submit" :disabled="del.busy || !del.v.password" data-testid="delete-go">永久刪除</button><button class="btn quiet" type="button" @click="deleting = false">取消</button></div>
      </form>
    </section>
  </div>
</template>
<style scoped>
.acc { max-width:640px; margin:0 auto; padding-top:10px }
.acc > .mute { font-size:14px; margin:4px 0 0 } .acc > .mute b { color:var(--ink) }
.panel { margin-top:18px; padding:18px 22px 20px }
.panel p { margin:4px 0 0; font-size:14px }
form { display:flex; flex-direction:column; gap:14px; margin-top:12px; max-width:380px } form > .btn { align-self:flex-start }
.rc { margin-top:8px }
.devs { list-style:none; margin:10px 0 0; padding:0 }
.devs li { display:flex; justify-content:space-between; align-items:center; gap:14px; padding:10px 0; border-top:1px solid var(--line) } .devs li:last-child { padding-bottom:0 }
.devs .chip { margin-left:8px }
.danger { margin-top:12px; color:var(--bad); border-color:var(--bad) }
.solid-danger { background:var(--bad); border-color:var(--bad) }
</style>
