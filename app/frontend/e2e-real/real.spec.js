import { test, expect } from '@playwright/test'
// 整頁截圖前先捲回頂端，否則固定的頂列會疊在頁面中段
async function shot(page, n, full = true) {
  if (full) { await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(150) }
  await page.screenshot({ path: `e2e-real/screenshots/${n}.png`, fullPage: full })
}

// 走完整的 demo 路徑：cs.CL 2015／2019／2020／2013 的轉向解讀、word2vec 兩種範圍的關係判讀、4 篇 related-work。
// DEMO_OFFLINE=0 跑一次就會把這些 LLM 快取補齊（約 0.2 美元）；DEMO_OFFLINE=1 再跑一次確認全部命中快取。
async function aiCard(page, year) {
  if (year != null) {
    await page.getByTestId(`year-${year}`).click()
    await expect(page).toHaveURL(new RegExp(`year=${year}`))
  }
  await expect(page.getByTestId('reps')).toBeVisible()
  // 等代表論文（含前一年）都載完再按；否則晚到的回應會把 AI 區塊重設回初始狀態
  await page.waitForLoadState('networkidle')
  await Promise.all([page.waitForResponse((r) => r.url().includes('/api/llm/shift')), page.getByTestId('ai-go').click()])
  await expect(page.getByTestId('ai-headline')).toBeVisible()
  await expect(page.getByTestId('ai-before').locator('li').first()).toBeVisible()
  await expect(page.getByTestId('ai-after').locator('li').first()).toBeVisible()
  await expect.poll(() => page.getByTestId('ai-summary').locator('.cite').count()).toBeGreaterThanOrEqual(2)
}

test('真實後端：cs.CL → 轉向解讀 → word2vec → 縱向查詢 → LLM', async ({ page }) => {
  test.setTimeout(600000)
  await page.goto('/')
  await expect(page.getByTestId('start-cs.CL')).toBeVisible()
  await expect(page.locator('footer')).toHaveCount(0)
  await expect(page.getByTestId('toggle-all')).toBeVisible() // 等「論文最多的類別」載入再截圖
  await shot(page, '01-home')
  await page.getByTestId('cat-input').fill('語言')
  await expect(page.getByTestId('cat-list')).toContainText('cs.CL')
  await shot(page, '01b-home-search', false)
  await page.getByTestId('cat-input').fill('cs.CL')
  await page.getByTestId('cat-input').press('Enter')

  // 時間軸：預設選到倍數最大的完整年份（2015）；時期條、篇數標示、三級用詞
  await expect(page).toHaveURL(/timeline\/category\/cs\.CL\?year=2015/)
  await expect(page.getByTestId('era-strip')).toContainText('transformer')
  await expect(page.getByTestId('year-count')).toContainText('2015 年論文數')
  await expect(page.getByTestId('shift-line')).toContainText('明顯轉向')
  await expect(page.getByTestId('shift-line')).not.toContainText('×')
  await page.getByTestId('shift-explain').click()
  await expect(page.getByTestId('shift-explainer')).toBeVisible()
  await aiCard(page, null)
  await page.waitForTimeout(600)
  await shot(page, '02a-timeline-2015')
  await page.getByTestId('shift-explain').click()

  await aiCard(page, 2019)
  await expect(page.getByTestId('shift-line')).toContainText('transformer')
  await page.waitForTimeout(600)
  await shot(page, '02b-timeline-2019')
  await aiCard(page, 2020)

  // 兩段時間比較（預設帶入最後兩個時期）
  await page.getByTestId('compare-go').click()
  await expect(page.getByTestId('compare-result')).toBeVisible()
  await page.getByTestId('compare').screenshot({ path: 'e2e-real/screenshots/02c-compare.png' })

  await aiCard(page, 2013)
  await expect(page.getByTestId('year-count')).toContainText('333')
  await expect(page.getByTestId('reps')).toContainText('Efficient Estimation of Word Representations')
  await page.waitForTimeout(600)
  await shot(page, '02-timeline-2013')

  // 縱向查詢：全 arXiv 的關係判讀與脈絡圖
  await page.getByTestId('reps').getByRole('link', { name: /Efficient Estimation of Word Representations/ }).click()
  await expect(page).toHaveURL(/vertical\/400371/)
  await expect(page.getByTestId('col-before')).toBeVisible()
  await expect(page.getByTestId('col-before').getByTestId('query-inspector')).toContainText('全 arXiv')
  await page.getByTestId('order-llm').click()
  await expect(page.getByTestId('rel-legend')).toBeVisible()
  await expect(page.getByTestId('lineage')).toBeVisible()
  await page.waitForTimeout(400)
  await shot(page, '03a-vertical-all-llm')

  // 只看 cs.CL：引用證據、關係判讀、related-work（4 篇）
  await page.getByTestId('scope-cs.CL').click()
  await expect(page.getByTestId('col-before')).toContainText('From Frequency to Meaning')
  await expect(page.getByTestId('col-after').getByText('引用種子').first()).toBeVisible()
  await expect(page.getByTestId('col-before').getByText('被種子引用').first()).toBeVisible()
  await shot(page, '03-vertical-vector')
  await page.getByTestId('order-llm').click()
  await expect(page.getByTestId('rel-legend')).toBeVisible()
  await expect(page.getByTestId('lineage')).toBeVisible()
  await shot(page, '04-vertical-llm')
  const boxes = page.getByTestId('col-before').getByTestId('result').locator('input[type=checkbox]')
  for (let i = 0; i < 4; i++) await boxes.nth(i).check()
  await page.getByTestId('draft-go').click()
  await expect(page.getByTestId('draft').locator('li').first()).toBeVisible()
  await expect(page.getByTestId('draft-groups')).toBeVisible()
  await page.waitForTimeout(400)
  await shot(page, '05-draft-drawer', false)
  await page.getByTestId('drawer-close').click()
  await page.getByTestId('theme-toggle').click()
  await page.waitForTimeout(300)
  await shot(page, '06-vertical-dark', false)
  await page.goBack()
  await expect(page.getByTestId('reps')).toBeVisible()
  await page.waitForTimeout(600)
  await shot(page, '07-timeline-dark', false)
})

// demo 快取補齊：12/15 現場會點、但上面主路徑沒走到的 AI 功能（離線 DEMO_OFFLINE=1 時要全部命中快取）。
// - 首頁三個「範例」chip（後兩個會呼叫 AI 解析；chip 文字就是快取鍵，不能改）
// - cs.CL 2014–2018、2022；cs.CV 2015、2021；首頁建議卡片帶到的年份（cs.LG 2017、stat.ML 2017）
// - 以 Attention Is All You Need（row 858497）為種子：全 arXiv 與只看 cs.CL 的關係解讀、全 arXiv 前人研究前 4 篇的 related-work
// 跑法與主路徑相同；第二次以後全部是快取，不會再計費。
test('demo 快取：範例 chip、轉向解讀、建議卡片、Attention 種子', async ({ page }) => {
  test.setTimeout(900000)
  page.setDefaultTimeout(120000) // 點不到（例如被遮住、按鈕不存在）時兩分鐘內失敗，不要卡到整個測試逾時
  const chip = (name) => page.locator('.hero .chip', { hasText: name })

  // 範例 1：cs.CL（直接對到類別，不呼叫 LLM）
  await page.goto('/')
  await chip('cs.CL').click()
  await expect(page.getByTestId('cat-list')).toContainText('cs.CL')

  // 範例 2：電腦視覺 → AI 解析 → cs.CV（落在 2015）。建議清單會蓋住下面的 chip，先清空搜尋框
  await page.getByTestId('cat-input').fill('')
  await chip('電腦視覺').click()
  await page.getByTestId('nl-go').click()
  await expect(page).toHaveURL(/timeline\/category\/cs\.CV/)
  await expect(page).toHaveURL(/year=2015/)
  await aiCard(page, null)
  await aiCard(page, 2021)

  // 範例 3：句子 → cs.CL 2018–2022（範圍內倍數最大的 2020）
  await page.goto('/')
  await chip('2018 到 2022 年自然語言處理的轉變').click()
  await page.getByTestId('nl-go').click()
  await expect(page).toHaveURL(/timeline\/category\/cs\.CL\?.*from=2018/)
  await expect(page.getByTestId('range-note')).toContainText('2018–2022')
  await aiCard(page, null)
  for (const y of [2018, 2022]) await aiCard(page, y)

  // cs.CL 完整時間軸：2014–2017
  await page.goto('/timeline/category/cs.CL?year=2014')
  await aiCard(page, null)
  for (const y of [2015, 2016, 2017]) await aiCard(page, y)

  // 首頁建議起點：每張卡片帶到的年份都要有轉向解讀
  for (const [label, year] of [['cs.CL', 2015], ['cs.CV', 2015], ['cs.LG', 2017], ['stat.ML', 2017]]) {
    await page.goto('/')
    await page.getByTestId(`start-${label}`).click()
    await expect(page).toHaveURL(new RegExp(`timeline/category/${label.replace('.', '\\.')}\\?year=${year}`))
    await aiCard(page, null)
  }
  await expect(page.getByTestId('shift-line')).toContainText('adversarial') // stat.ML 2017

  // Attention Is All You Need 當種子
  await page.goto('/vertical/858497')
  await expect(page.getByTestId('col-before')).toBeVisible()
  await expect(page.locator('h1')).toContainText('Attention Is All You Need')
  await page.getByTestId('order-llm').click()
  await expect(page.getByTestId('rel-legend')).toBeVisible()
  await expect(page.getByTestId('lineage')).toBeVisible()
  const boxes = page.getByTestId('col-before').getByTestId('result').locator('input[type=checkbox]')
  for (let i = 0; i < 4; i++) await boxes.nth(i).check()
  await page.getByTestId('draft-go').click()
  await expect(page.getByTestId('draft').locator('li').first()).toBeVisible()
  await page.getByTestId('drawer-close').click()
  await Promise.all([page.waitForResponse((r) => r.url().includes('/api/vertical')), page.getByTestId('scope-cs.CL').click()])
  await expect(page.getByTestId('scope-cs.CL')).toHaveAttribute('aria-pressed', 'true')
  await page.waitForTimeout(500)
  await page.getByTestId('order-llm').click()
  await expect(page.getByTestId('rel-legend')).toBeVisible()
})

test('真實後端：論文搜尋（拼錯更正、被引數先驗、標題完全相符、filter）', async ({ page }) => {
  test.setTimeout(300000)
  await page.goto('/')
  // 首頁：單一常見詞 → 論文建議第一篇是 Attention Is All You Need（被引數先驗）
  await page.getByTestId('cat-input').fill('atention')
  await expect(page.getByTestId('paper-suggest')).toBeVisible()
  await expect(page.getByTestId('paper-suggest')).toContainText('已更正 atention → attention')
  await expect(page.getByTestId('paper-suggest').locator('.paper-sug').first()).toContainText('Attention Is All You Need')
  await shot(page, '07-home-paper-suggest', false)
  // 搜尋頁：完整標題 → 標題完全相符排第一
  await page.goto('/search?q=' + encodeURIComponent('Not All Attention Is All You Need'))
  await expect(page.getByTestId('search-result').first()).toContainText('Not All Attention Is All You Need')
  await expect(page.getByTestId('search-result').first()).toContainText('標題完全相符')
  // 類別＋年份 filter：每筆都符合
  await page.goto('/search?q=graph%20neural%20netw&cat=cs.LG&from=2019&to=2020')
  await expect(page.getByTestId('search-result').first()).toBeVisible()
  const metas = await page.getByTestId('search-result').locator('.paper-meta').allTextContents()
  expect(metas.length).toBeGreaterThan(5)
  for (const m of metas) expect(m).toMatch(/20(19|20)-/)
  await shot(page, '08-search')
})

test('真實後端：作者時間軸、代表論文、同作者範圍（不呼叫 LLM）', async ({ page }) => {
  test.setTimeout(300000)
  await page.goto('/')
  await expect(page.getByTestId('author-starts')).toContainText('Yoshua Bengio')
  await page.getByTestId('cat-input').fill('yoshua bengio')
  await page.getByTestId('author-suggest').getByRole('link', { name: /Yoshua Bengio/ }).first().click()
  await expect(page).toHaveURL(/timeline\/author\/A5086198262\?year=/)
  await expect(page.locator('h1')).toHaveText('Yoshua Bengio')
  await expect(page.getByTestId('year-2000')).toBeDisabled() // 沒有論文的年份留在軸上，但不能選
  await expect(page.getByTestId('reps').getByTestId('query-line')).toContainText('作者 Yoshua Bengio')
  // 代表論文每一篇都要是這位作者的（標題列只列前 4 位，直接查作者清單）
  const rows = await page.getByTestId('reps').locator('[data-row]').evaluateAll((els) => els.map((e) => e.dataset.row))
  expect(rows.length).toBeGreaterThan(2)
  for (const r of rows) expect((await (await page.request.get(`/api/papers/${r}/authors`)).json()).map((a) => a.id)).toContain('A5086198262')
  await expect(page.getByTestId('compare-result')).toContainText('A 1995–')
  await page.waitForTimeout(600)
  await shot(page, '09-author-timeline')
  // 種子頁改成只看同一位作者
  await page.goto('/vertical/858497')
  const sel = page.getByTestId('scope-author')
  const value = await sel.locator('option', { hasText: 'Noam Shazeer' }).getAttribute('value')
  await sel.selectOption(value)
  await expect(page.getByTestId('col-after').getByTestId('query-line')).toContainText('只看 作者 Noam Shazeer')
  const got = await page.getByTestId('result').evaluateAll((els) => els.map((e) => e.dataset.row))
  expect(got.length).toBeGreaterThan(0)
  for (const r of got) expect((await (await page.request.get(`/api/papers/${r}/authors`)).json()).map((a) => 'author:' + a.id)).toContain(value)
  await shot(page, '10-vertical-author')
})

test('真實後端：訪客收藏與匯入 → 註冊併入 → 推薦論文 → 登出再登入 → 刪除帳號（不呼叫 LLM）', async ({ page }) => {
  test.setTimeout(300000)
  const name = 'e2e' + Date.now().toString(36), PW = 'correct horse 42'
  const count = page.getByTestId('library-count')
  // 訪客：從搜尋結果、類別頁、作者頁收藏
  await page.goto('/search?q=attention is all you need&cat=cs.CL')
  await page.getByTestId('search-result').first().getByTestId('save').click()
  await page.getByRole('button', { name: '收藏搜尋條件' }).click()
  await page.goto('/vertical/400371')
  await page.getByRole('button', { name: '收藏論文' }).click()
  await page.goto('/timeline/author/A5086198262')
  await page.getByRole('button', { name: '收藏作者' }).click()
  await page.goto('/timeline/category/cs.CL')
  await page.getByRole('button', { name: '收藏類別' }).click()
  await expect(count).toHaveText('5')
  // 用 arXiv 編號匯入：BERT 在資料裡，另一個編號不存在
  await page.goto('/library')
  await page.getByTestId('export-menu').click()
  await page.getByTestId('import-papers').click()
  await page.getByTestId('paste').fill('https://arxiv.org/abs/1810.04805v2\n1909.99999')
  await page.getByTestId('add-go').click()
  await expect(page.getByTestId('missing')).toContainText('1909.99999')
  await expect(page.getByTestId('saved-item').first()).toContainText('BERT: Pre-training of Deep Bidirectional Transformers')
  await expect(count).toHaveText('6')
  // 註冊：收藏併入帳號
  await page.goto('/register?next=/library')
  await page.locator('#username').fill(name)
  await page.locator('#password').fill(PW)
  await page.getByTestId('submit').click()
  await expect(page.getByTestId('recovery-code')).toBeVisible()
  await expect(page.getByTestId('notice')).toContainText('已加入 6 筆收藏')
  await page.getByTestId('recovery-done').click()
  await expect(page.getByTestId('saved-item')).toHaveCount(3)
  await expect(page.getByTestId('saved-item').first()).toContainText('被引')
  await shot(page, '11-library')
  // 推薦：不含已收藏的，類別條件對每一篇都成立
  await page.getByTestId('tab-recommend').click()
  await expect(page.getByTestId('rec-result').first()).toBeVisible()
  await page.getByTestId('rec-cat').selectOption('cs.CL')
  await expect(page.getByTestId('query-line')).toContainText('cs.CL')
  await expect(page.getByTestId('rec-result')).toHaveCount(20)
  const rows = await page.getByTestId('rec-result').evaluateAll((els) => els.map((e) => e.dataset.row))
  expect(rows).not.toContain('400371')
  for (const r of rows) expect((await (await page.request.get(`/api/papers/${r}`)).json()).labels).toContain('cs.CL')
  await shot(page, '12-recommend')
  // 登出後看不到，重新登入還在
  await page.getByTestId('account-menu').click()
  await page.getByTestId('logout').click()
  await expect(page.getByTestId('library-empty')).toBeVisible()
  await page.goto('/login?next=/library')
  await page.locator('#username').fill(name)
  await page.locator('#password').fill('wrong password')
  await page.getByTestId('submit').click()
  await expect(page.getByTestId('form-error')).toContainText('帳號或密碼不正確')
  await page.locator('#password').fill(PW)
  await page.getByTestId('submit').click()
  await expect(count).toHaveText('6')
  // 刪除帳號：之後不能再登入
  await page.goto('/account')
  await expect(page.getByTestId('sessions').getByRole('listitem')).toHaveCount(1)
  await page.getByTestId('delete-open').click()
  await page.locator('#del_password').fill(PW)
  await page.getByTestId('delete-go').click()
  await expect(page.getByTestId('nav-login')).toBeVisible()
  expect((await page.request.post('/api/auth/login', { data: { username: name, password: PW } })).status()).toBe(401)
})
