// arXiv 類別的中文名稱與分組（只收常見類別；查不到時顯示代碼本身）
export const GROUPS = [
  ['cs', '電腦科學'], ['stat', '統計'], ['math', '數學'], ['physics', '物理'], ['astro-ph', '天文物理'],
  ['cond-mat', '凝態物理'], ['hep', '高能物理'], ['quant-ph', '量子物理'], ['gr-qc', '廣義相對論'],
  ['nucl', '核物理'], ['nlin', '非線性科學'], ['q-bio', '計量生物'], ['q-fin', '計量金融'], ['eess', '電機與系統'], ['econ', '經濟'],
]
export const NAMES = {
  'cs.CL': '計算語言學（自然語言處理）', 'cs.CV': '電腦視覺', 'cs.LG': '機器學習', 'cs.AI': '人工智慧',
  'cs.IR': '資訊檢索', 'cs.NE': '神經與演化計算', 'cs.RO': '機器人學', 'cs.CR': '密碼學與資安',
  'cs.DS': '資料結構與演算法', 'cs.DB': '資料庫', 'cs.DC': '分散式與平行計算', 'cs.SE': '軟體工程',
  'cs.HC': '人機互動', 'cs.IT': '資訊理論', 'cs.NI': '網路與網際網路架構', 'cs.SI': '社群與資訊網路',
  'cs.SY': '系統與控制', 'cs.CY': '電腦與社會', 'cs.LO': '計算機邏輯', 'cs.CC': '計算複雜度',
  'cs.GT': '賽局理論', 'cs.PL': '程式語言', 'cs.SD': '聲音', 'cs.MA': '多代理人系統', 'cs.GR': '電腦圖學',
  'cs.DM': '離散數學', 'cs.CG': '計算幾何', 'cs.NA': '數值分析', 'cs.MM': '多媒體', 'cs.AR': '硬體架構',
  'stat.ML': '機器學習（統計）', 'stat.ME': '統計方法', 'stat.AP': '應用統計', 'stat.TH': '統計理論', 'stat.CO': '統計計算',
  'math.OC': '最佳化與控制', 'math.PR': '機率', 'math.ST': '統計理論', 'math.CO': '組合數學', 'math.NA': '數值分析',
  'math.AP': '偏微分方程分析', 'math.AG': '代數幾何', 'math.DG': '微分幾何', 'math.NT': '數論', 'math.MP': '數學物理',
  'math-ph': '數學物理', 'math.IT': '資訊理論', 'math.DS': '動力系統', 'math.FA': '泛函分析', 'math.GT': '幾何拓樸',
  'hep-ph': '高能物理：現象學', 'hep-th': '高能物理：理論', 'hep-ex': '高能物理：實驗', 'hep-lat': '高能物理：晶格',
  'quant-ph': '量子物理', 'gr-qc': '廣義相對論與量子宇宙學', 'astro-ph': '天文物理',
  'astro-ph.GA': '星系天文物理', 'astro-ph.CO': '宇宙學', 'astro-ph.SR': '太陽與恆星', 'astro-ph.HE': '高能天文現象',
  'astro-ph.EP': '地球與行星', 'astro-ph.IM': '天文儀器與方法',
  'cond-mat.mtrl-sci': '材料科學', 'cond-mat.mes-hall': '介觀與奈米物理', 'cond-mat.str-el': '強關聯電子',
  'cond-mat.stat-mech': '統計力學', 'cond-mat.supr-con': '超導', 'cond-mat.soft': '軟凝態物質',
  'nucl-th': '核物理：理論', 'nucl-ex': '核物理：實驗', 'physics.optics': '光學', 'physics.flu-dyn': '流體力學',
  'eess.SP': '訊號處理', 'eess.IV': '影像與視訊處理', 'eess.AS': '音訊與語音處理', 'eess.SY': '系統與控制',
  'q-bio.QM': '計量方法（生物）', 'q-bio.NC': '神經與認知', 'q-fin.ST': '金融統計', 'econ.EM': '計量經濟',
}
export const nameOf = (label) => NAMES[label] || ''
export function groupOf(label) {
  const g = GROUPS.find(([p]) => label === p || label.startsWith(p + '.') || label.startsWith(p + '-'))
  return g ? g[1] : '其他'
}
// 首頁的建議起點。「含引用證據」標籤由 /openalex/coverage 依實際抓取覆蓋率決定（見 coverageChip）
// year：卡片直接帶到的年份，hint 要和那一年 /timeline 的轉變詞（shift.terms.up）一致。
// 不能交給時間軸的預設（倍數最大的完整年份）：stat.ML 的最大倍數是 2021 年（23.98×），
// 那是跨類別投稿造成的假象（2021 年篇數驟降），不是真正的研究轉向；2017 年的 up 詞是 deep、neural、adversarial。
// 離線 demo 快取（e2e-real/real.spec.js）也照這些年份預先產生 AI 解讀。
export const FEATURED = [
  { label: 'cs.CL', year: 2015, hint: '2015：從統計語言學轉向神經網路與詞向量' },
  { label: 'cs.CV', year: 2015, hint: '2015：深度學習（CNN）進入電腦視覺' },
  { label: 'cs.LG', year: 2017, hint: '2017：生成對抗網路與深度學習成為主流' },
  { label: 'stat.ML', year: 2017, hint: '2017：深度神經網路與對抗式（GAN）方法興起' },
]
// OpenAlex 覆蓋率 → 首頁標籤：≥ 90% 視為「含引用證據」，不足時顯示目前抓到的比例；沒有資料回 null
export const COVERAGE_READY = 0.9
export function coverageChip(c) {
  if (!c || c.total == null || c.coverage == null) return null
  const of = `OpenAlex 引用資料：${Number(c.fetched).toLocaleString('en-US')}／${Number(c.total).toLocaleString('en-US')} 篇`
  if (c.coverage >= COVERAGE_READY) return { cls: 'good', text: '含引用證據', title: of }
  if (c.coverage <= 0) return { cls: 'plain', text: '尚無引用資料', title: of }
  const pct = Math.floor(c.coverage * 100)
  return { cls: '', text: `引用資料 ${pct < 1 ? '<1' : pct}%`, title: of + '；其餘仍在抓取，缺資料的論文顯示「尚無引用資料」' }
}
