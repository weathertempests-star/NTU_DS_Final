// LLM 錯誤分類（契約見 docs/contracts/part-d.md「LLM 錯誤碼」）：
// 只有 detail === 'llm_unavailable'（沒有 key、離線且快取未命中）代表這個功能在本次工作階段不能用，可以隱藏；
// 其他錯誤（限流 llm_rate_limited、連線／逾時 llm_connection、502 系列、網路中斷）都是暫時性的，要保留按鈕讓使用者重試。
export const isLlmOff = (e) => e?.detail === 'llm_unavailable'
export const llmState = (e) => (isLlmOff(e) ? 'unavailable' : 'error')
// 介面上 AI 功能的統一用語
export const AI = {
  retry: '暫時失敗，請重試',
}
