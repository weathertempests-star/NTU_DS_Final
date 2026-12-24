// 畫面左下的短訊息，一次一則。action：{ label, run } 執行動作，或 { label, to } 前往頁面；saved：剛收藏的項目，旁邊放「加入清單」
import { reactive } from 'vue'
export const notice = reactive({ text: '', bad: false, action: null, saved: [] })
let timer = null
export function notify(text, { action = null, bad = false, saved = [] } = {}) {
  Object.assign(notice, { text, bad, action, saved })
  resume()
}
export function dismiss() { clearTimeout(timer); Object.assign(notice, { text: '', action: null, saved: [] }) }
// 滑鼠或焦點停在訊息上時不要自動消失
export const hold = () => clearTimeout(timer)
export function resume() { clearTimeout(timer); timer = setTimeout(dismiss, notice.action || notice.bad || notice.saved.length ? 8000 : 4000) }
