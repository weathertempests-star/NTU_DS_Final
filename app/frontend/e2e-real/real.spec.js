import { test, expect } from '@playwright/test'
// 整頁截圖前先捲回頂端，否則固定的頂列會疊在頁面中段
async function shot(page, n, full = true) {
  if (full) { await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(150) }
  await page.screenshot({ path: `e2e-real/screenshots/${n}.png`, fullPage: full })
}

// 走完整的 demo 路徑：cs.CL 2015／2019／2020／2013 的 AI 轉變卡、word2vec 兩種範圍的關係判讀、4 篇 related-work。
// DEMO_OFFLINE=0 跑一次就會把這些 LLM 快取補齊（約 0.2 美元）；DEMO_OFFLINE=1 再跑一次確認全部命中快取。
async function aiCard(page, year) {
  if (year != null) {
    await page.getByTestId(`year-${year}`).click()
    await expect(page).toHaveURL(new RegExp(`year=${year}`))
  }
  await expect(page.getByTestId('reps')).toBeVisible()
  await page.getByTestId('ai-go').click()
  await expect(page.getByTestId('ai-headline')).toBeVisible()
  await expect(page.getByTestId('ai-before').locator('li').first()).toBeVisible()
  await expect(page.getByTestId('ai-after').locator('li').first()).toBeVisible()
  await expect.poll(() => page.getByTestId('ai-summary').locator('.cite').count()).toBeGreaterThanOrEqual(2)
}

test('真實後端：cs.CL → 轉變卡 → word2vec → 縱向查詢 → LLM', async ({ page }) => {
  test.setTimeout(600000)
  await page.goto('/')
  await expect(page.getByTestId('start-cs.CL')).toBeVisible()
  await expect(page.getByTestId('start-cs.CL').getByTestId('coverage-chip')).toHaveText('含引用證據')
  await expect(page.getByTestId('toggle-all')).toBeVisible() // 等「論文最多的領域」載入再截圖
  await shot(page, '01-home')
  await page.getByTestId('cat-input').fill('語言')
  await expect(page.getByTestId('cat-list')).toContainText('cs.CL')
  await shot(page, '01b-home-search', false)
  await page.getByTestId('cat-input').fill('cs.CL')
  await page.getByTestId('cat-input').press('Enter')

  // 時間軸：預設選到倍數最大的完整年份（2015）；時期條、篇數標示、三級用詞
  await expect(page).toHaveURL(/timeline\/category\/cs\.CL\?year=2015/)
  await expect(page.getByTestId('era-strip')).toContainText('transformer')
  await expect(page.getByTestId('year-count')).toContainText('2015 年新發表')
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
  await expect(page.getByTestId('col-after').getByText('引用了種子').first()).toBeVisible()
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
