import { test, expect, type Page } from '@playwright/test'

const billId = '14141414-1414-4141-8141-141414141414'
const candidates = (a: unknown, b: unknown) => [
  { model: 'model-A', value: a }, { model: 'model-B', value: b },
]

async function mockAnnotation(page: Page) {
  let savedValue = '中山美紀'
  let savedTableValue = 100
  let saved = false
  const writes: any[] = []
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    if (method === 'PUT' && path === '/api/v1/bills/' + billId + '/annotation') {
      const body = route.request().postDataJSON()
      writes.push(body)
      savedValue = body.values['name:差异待复核']
      for (const edit of body.table_edits ?? []) {
        const firstRow = edit.rows?.find((row: any) => row.row_id === 'R001')
        if (firstRow) savedTableValue = firstRow.cells['金額']
      }
      saved = true
      await route.fulfill({ json: { data: { version: 1, annotation_state: 'ANNOTATED', row_id_map: {} } } })
      return
    }
    if (method !== 'GET') {
      await route.fulfill({ status: 405, json: { detail: 'unexpected write' } })
      return
    }
    let data: unknown = { items: [], total: 0 }
    if (path === '/api/v1/bills') data = {
      items: [{ id: billId, stem: 'phase14_D1', bill_type: 'HG02-001',
        classification_state: 'CLASSIFIED', annotation_state: saved ? 'ANNOTATED' : 'UNANNOTATED',
        ready: true, recognition_date: '2026-12-15', source_relative_path: 'phase14.pdf',
        has_exception: false, version: saved ? 1 : 0 }], total: 1,
    }
    if (path === '/api/v1/bills/summary') data = {
      total: 1, annotated: saved ? 1 : 0, unannotated: saved ? 0 : 1, not_required: 0, exceptions: 0,
    }
    if (path === '/api/v1/phase10/bill-types') data = { items: [] }
    if (path === '/api/v1/bills/' + billId + '/annotation') data = {
      id: billId, stem: 'phase14_D1', bill_type: 'HG02-001', classification_state: 'CLASSIFIED',
      annotation_state: saved ? 'ANNOTATED' : 'UNANNOTATED', ready: true,
      recognition_date: '2026-12-15', source_relative_path: 'phase14.pdf',
      source: saved ? 'STANDARD_ANSWER' : 'RESULT_JSON',
      version: saved ? 1 : 0, images: [], blocked_reason: null, is_mock: true,
      fields: [
        { key: 'name:差异待复核', name: '差异待复核', value: savedValue, needReview: true, candidates: candidates('中山美紀','中山美記') },
        { key: 'name:差异非待复核', name: '差异非待复核', value: '', needReview: false, candidates: candidates('', '有值') },
        { key: 'name:日期等价', name: '日期等价', value: '2026-07-08', needReview: false, candidates: candidates('2026/07/08','2026-07-08') },
        { key: 'name:同模型重复', name: '同模型重复', value: 'A', needReview: true,
          candidates: [{ model: 'model-A', value: 'A' }, { model: 'model-A', value: 'B' }] },
        { key: 'name:缺失模型身份', name: '缺失模型身份', value: 'A', needReview: false,
          candidates: [{ model: '未标识模型', value: 'B' }, { model: 'model-A', value: 'A' }] },
      ],
      tables: [{
        table_key: 'table:0:明細', tableName: '明細', columns: ['診療日', '金額'],
        editable: true, blocked_reason: null, deleted_rows: [],
        rows: [
          { row_id: 'R001', row_kind: 'ORIGINAL', cells: { 診療日: '2026-11-01', 金額: savedTableValue },
            review_columns: ['金額'], candidates: {
              診療日: candidates('2026-11-01','2026/11/01'),
              金額: candidates(100,200),
            } },
          { row_id: 'R002', row_kind: 'ORIGINAL', cells: { 診療日: '2026-11-02', 金額: 200 },
            review_columns: [], candidates: { 診療日: candidates('2026-11-02','2026-11-03'), 金額: candidates(200,200) } },
          { row_id: 'R003', row_kind: 'ORIGINAL', cells: { 診療日: '2026-11-04', 金額: 300 },
            review_columns: ['診療日'], candidates: { 診療日: candidates('2026-11-04','2026-11-04'), 金額: candidates(300,300) } },
          { client_row_id: 'draft-added', row_kind: 'ADDED', cells: { 診療日: '', 金額: '' },
            review_columns: [], candidates: {} },
        ],
      }],
    }
    await route.fulfill({ json: { data } })
  })
  return writes
}

test('Phase 14: ordinary differences, normalized equality, intersection, save and preserved candidates', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 950 })
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  const writes = await mockAnnotation(page)
  await page.goto('/annotation')
  const rows = page.locator('.field-row')
  await expect(rows).toHaveCount(5)
  await expect(page.locator('.review-toolbar')).toContainText('模型不一致 4')
  await expect(page.locator('.review-toolbar')).toContainText('待确认 4')
  await page.locator('.review-toolbar .el-switch').nth(1).click()
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(0)).toContainText('差异待复核')
  await expect(rows.nth(1)).toContainText('差异非待复核')
  await page.locator('.review-toolbar .el-switch').nth(0).click()
  await expect(rows).toHaveCount(1)
  const target = rows.first()
  await target.locator('textarea').click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  await page.locator('.model-candidate:visible').nth(1).click()
  await expect(target.locator('textarea')).toHaveValue('中山美記')
  await expect(page.locator('.review-toolbar')).toContainText('模型不一致 4')
  await page.getByRole('button', { name: '确认并保存' }).click()
  await expect(page.locator('.review-toolbar')).toContainText('模型不一致 4')
  await expect(rows).toHaveCount(1)
  await rows.first().locator('textarea').click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  expect(writes).toHaveLength(1)
  expect(writes[0].values['name:差异待复核']).toBe('中山美記')
  expect(JSON.stringify(writes[0])).not.toContain('candidates')
  expect(JSON.stringify(writes[0])).not.toContain('needReview')
  expect(errors).toEqual([])
})

test('Phase 14: table cells use original row relations and filters intersect without changing review-only behavior', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 950 })
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  const writes = await mockAnnotation(page)
  await page.goto('/annotation')
  await page.getByRole('button', { name: /表格字段/ }).click()
  const tableRows = page.locator('.table-editor .el-table__body-wrapper tbody tr')
  await expect(tableRows).toHaveCount(4)
  await page.locator('.review-toolbar .el-switch').nth(0).click()
  await expect(tableRows).toHaveCount(2)
  // The existing "only review" mode must still show all cells in reviewed rows.
  await expect(page.locator('.table-editor .el-table__header-wrapper thead th')).toHaveCount(4)
  await page.locator('.review-toolbar .el-switch').nth(1).click()
  await expect(tableRows).toHaveCount(1)
  await expect(page.locator('.table-editor .el-table__header-wrapper thead th')).toHaveCount(3)
  await expect(page.locator('.model-candidate:visible')).toHaveCount(0)
  await page.locator('.model-disagreement-cell input').click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  await page.locator('.model-candidate:visible').nth(1).click()
  await expect(page.locator('.model-disagreement-cell input')).toHaveValue('200')
  await expect(page.locator('.review-toolbar')).toContainText('模型不一致 4')
  await page.locator('.review-toolbar .el-switch').nth(0).click()
  await expect(tableRows).toHaveCount(2)
  await page.locator('.review-toolbar .el-switch').nth(1).click()
  await expect(tableRows).toHaveCount(4)
  expect(writes).toHaveLength(0)
  expect(errors).toEqual([])
})

test('Phase 14: table candidate disagreement persists after saving the answer', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 950 })
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  const writes = await mockAnnotation(page)
  await page.goto('/annotation')
  await page.locator('.review-toolbar .el-switch').nth(1).click()
  await page.getByRole('button', { name: /表格字段/ }).click()
  await expect(page.locator('.model-disagreement-cell input')).toHaveCount(2)
  const firstCell = page.locator('.model-disagreement-cell input').first()
  await firstCell.click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  await page.locator('.model-candidate:visible').nth(1).click()
  await expect(firstCell).toHaveValue('200')
  await page.getByRole('button', { name: '确认并保存' }).click()
  await expect(page.locator('.review-toolbar')).toContainText('模型不一致 4')
  await page.getByRole('button', { name: /表格字段/ }).click()
  const selected = page.locator('.model-disagreement-cell input').first()
  await expect(selected).toHaveValue('200')
  await selected.click()
  await expect(page.locator('.model-candidate:visible')).toHaveCount(2)
  expect(writes).toHaveLength(1)
  expect(writes[0].table_edits).toHaveLength(1)
  expect(writes[0].table_edits[0].rows[0].cells['金額']).toBe(200)
  expect(JSON.stringify(writes[0].table_edits)).not.toContain('candidates')
  expect(JSON.stringify(writes[0].table_edits)).not.toContain('needReview')
  expect(errors).toEqual([])
})

test('Phase 17: IVS font actually renders distinct glyphs and selected characters can be replaced losslessly', async ({ page }) => {
  await page.setViewportSize({width:1600,height:950})
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  const writes = await mockAnnotation(page)
  await page.goto('/annotation')
  const field = page.locator('.field-row textarea').first()
  const one = '\u9AD9\u8FBB\u{E0100} \u5178\u5B50'
  const two = '\u9AD9\u8FBB\u{E0101} \u5178\u5B50'
  await expect(field).toBeVisible()
  await field.fill(one)
  const glyphs = await page.evaluate(async () => {
    const font = '48px "IDP Japanese IVS"'
    const loaded = await document.fonts.load(font, '\u8FBB\u{E0100}\u8FBB\u{E0101}')
    await document.fonts.ready
    const canvas = document.createElement('canvas')
    canvas.width=100; canvas.height=100
    const ctx = canvas.getContext('2d')!
    function draw(text: string) {
      ctx.clearRect(0,0,100,100)
      ctx.font=font
      ctx.fillText(text,12,65)
      return canvas.toDataURL()
    }
    return { loaded: loaded.some(f=>f.status==='loaded'), distinct: draw('\u8FBB\u{E0100}') !== draw('\u8FBB\u{E0101}') }
  })
  expect(glyphs).toEqual({loaded:true,distinct:true})
  expect(await field.evaluate(e=>getComputedStyle(e).fontFamily)).toContain('IDP Japanese IVS')
  await field.evaluate((e: HTMLTextAreaElement)=>{ e.focus(); e.setSelectionRange(1,4) })
  await field.press('Alt+v')
  const dialog = page.getByRole('dialog', {name:'选择异体字'})
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:/U\+8FBB U\+E0101/}).click()
  await expect(field).toHaveValue(two)
  await page.getByRole('button',{name:'确认并保存'}).click()
  await expect.poll(()=>writes.length).toBe(1)
  expect(writes[0].values['name:差异待复核']).toBe(two)
  await expect(field).toHaveValue(two)
  await page.getByRole('button',{name:/表格字段/}).click()
  const cell=page.locator('.table-editor .el-table__body-wrapper tbody tr').first().locator('input').first()
  await cell.fill(one)
  await cell.evaluate((e: HTMLInputElement)=>{e.focus();e.setSelectionRange(1,2)})
  await cell.dispatchEvent('contextmenu',{bubbles:true,cancelable:true})
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:/U\+8FBB U\+E0101/}).click()
  await expect(cell).toHaveValue(two)
  expect(errors).toEqual([])
})


test('Phase 17.6: caret in IVS sequence, selected base-only, and high/ladder-high bidirectional choice', async ({ page }) => {
  const writes = await mockAnnotation(page)
  await page.goto('/annotation')
  const field = page.locator('.field-row textarea').first()
  const name = '髙辻\u{E0101} 典子'
  const dialog = page.getByRole('dialog', {name:'选择异体字'})
  await field.fill(name)
  // A selected base codepoint must include its invisible variation selector on replacement.
  await field.evaluate((e: HTMLTextAreaElement) => { e.focus(); e.setSelectionRange(1, 2) })
  await field.press('Alt+v')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button',{name:/U\+8FBB U\+E0100/})).toHaveCount(1)
  await dialog.getByRole('button',{name:/U\+8FBB U\+E0100/}).click()
  await expect(field).toHaveValue('髙辻\u{E0100} 典子')
  // Caret inside the invisible VS codepoint also resolves to the full cluster.
  await field.evaluate((e: HTMLTextAreaElement) => { e.focus(); e.setSelectionRange(3, 3) })
  await field.press('Alt+v')
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:/U\+8FBB U\+E0101/}).click()
  await expect(field).toHaveValue(name)
  // High and ladder-high must appear together and preserve exact code points.
  await field.fill('高辻 典子')
  await field.evaluate((e: HTMLTextAreaElement) => { e.focus(); e.setSelectionRange(0, 1) })
  await field.press('Alt+v')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button',{name:/U\+9AD8$/})).toHaveCount(1)
  await expect(dialog.getByRole('button',{name:/U\+9AD9$/})).toHaveCount(1)
  await dialog.getByRole('button',{name:/U\+9AD9$/}).click()
  await expect(field).toHaveValue('髙辻 典子')
  await field.evaluate((e: HTMLTextAreaElement) => { e.focus(); e.setSelectionRange(0, 1) })
  await field.press('Alt+v')
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:/U\+9AD8$/}).click()
  await expect(field).toHaveValue('高辻 典子')
  // Automatic hint after selecting a supported character; no permanent toolbar.
  await field.evaluate((e: HTMLTextAreaElement) => { e.focus(); e.setSelectionRange(1, 2) })
  await field.dispatchEvent('mouseup',{bubbles:true})
  const shortcut = page.locator('.japanese-variant-shortcut')
  await expect(shortcut).toBeVisible()
  await shortcut.getByRole('button',{name:'选择异体字'}).click()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button',{name:/U\+8FBB U\+E0101/}).click()
  await expect(field).toHaveValue('高辻\u{E0101} 典子')
  await page.getByRole('button',{name:'确认并保存'}).click()
  await expect.poll(()=>writes.length).toBe(1)
  expect(writes[0].values['name:差异待复核']).toBe('高辻\u{E0101} 典子')
})


test('Phase 17.7: selected tsuji IVS must change the real annotation textarea glyph, not only codepoints', async ({page}) => {
  const writes=await mockAnnotation(page)
  await page.goto('/annotation')
  const field=page.locator('.field-row textarea').first()
  await expect(field).toBeVisible()
  await page.evaluate(async()=>{await document.fonts.load('50px "IDP Japanese IVS"','\u8FBB\u{E0100}\u8FBB\u{E0101}')})
  const one='\u8FBB\u{E0100}', two='\u8FBB\u{E0101}'
  await field.fill(one)
  const before=await field.screenshot()
  await field.evaluate((e:HTMLTextAreaElement)=>{e.focus();e.setSelectionRange(0,1)})
  await field.press('Alt+v')
  const dialog=page.getByRole('dialog',{name:'选择异体字'})
  await expect(dialog).toBeVisible()
  const candidate=dialog.getByRole('button',{name:/U\+8FBB U\+E0101/})
  await expect(candidate).toBeVisible()
  await candidate.click()
  await expect(field).toHaveValue(two)
  await field.evaluate((e:HTMLTextAreaElement)=>{e.blur();e.setSelectionRange(0,0)})
  const after=await field.screenshot()
  expect(after.equals(before)).toBe(false)
  const measure=await field.evaluate(e=>{
    const s=getComputedStyle(e)
    return {font:s.fontFamily,weight:s.fontWeight,size:s.fontSize,lang:e.lang,htmlLang:document.documentElement.lang,
      actual:[...(e as HTMLTextAreaElement).value].map(ch=>'U+'+ch.codePointAt(0)!.toString(16))}
  })
  expect(measure.actual).toEqual(['U+8fbb','U+e0101'])
  expect(measure.font).toContain('IDP Japanese IVS')
  console.log('PHASE177_REAL_TEXTAREA',JSON.stringify(measure))
  await page.getByRole('button',{name:'确认并保存'}).click()
  await expect.poll(()=>writes.length).toBe(1)
  expect(writes[0].values['name:差异待复核']).toBe(two)
})
