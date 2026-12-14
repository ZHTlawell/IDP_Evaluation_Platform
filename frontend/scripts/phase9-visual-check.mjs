import { chromium } from '@playwright/test'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const routes = [
  ['dashboard', '/'],['datasets', '/datasets'],['recognition', '/recognition'],
  ['annotation', '/annotation'],['evaluation', '/evaluation'],['reports', '/reports'],
  ['quality', '/quality'],['exceptions', '/exceptions'],['settings', '/settings']
]
const viewports = [
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 }
]
const output = resolve('..', 'workspace', 'recovery', 'phase9_ui_screenshots')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ channel: 'msedge', headless: true })
const results = []
for (const size of viewports) {
  const page = await browser.newPage({ viewport: size, deviceScaleFactor: 1 })
  const errors = []
  page.on('pageerror', err => errors.push(err.message))
  for (const [name, route] of routes) {
    errors.length = 0
    let status = 'ok'
    try {
      await page.goto('http://127.0.0.1:5173' + route, { waitUntil: 'domcontentloaded', timeout: 20000 })
      await page.locator('h1').first().waitFor({ state: 'visible', timeout: 10000 })
      await page.waitForTimeout(350)
      await page.screenshot({ path: resolve(output, `${name}-${size.width}.png`), fullPage: true, animations: 'disabled' })
    } catch (err) { status = String(err) }
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
      h1: document.querySelector('h1')?.textContent?.trim() || '',
    })).catch(() => ({viewport: 0, scrollWidth:0, h1:''}))
    results.push({ page: name, width: size.width, status, overflow: Math.max(0,dimensions.scrollWidth - dimensions.viewport), title:dimensions.h1, pageErrors:[...errors] })
  }
  await page.close()
}
const focusPage = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 })
await focusPage.goto('http://127.0.0.1:5173/annotation', { waitUntil: 'domcontentloaded' })
await focusPage.getByRole('button', { name: '专注标注' }).click()
await focusPage.screenshot({ path: resolve(output,'annotation-focus-1440.png'), fullPage: true, animations: 'disabled' })
const focusTop = await focusPage.locator('.annotation-workspace').evaluate(el => el.getBoundingClientRect().top)
console.log('PHASE9_ANNOTATION_FOCUS_TOP',focusTop)
await focusPage.close()
await browser.close()
await writeFile(resolve(output,'audit.json'),JSON.stringify(results,null,2),'utf8')
for (const x of results) console.log(`${x.width} ${x.page} ${x.status} overflow=${x.overflow} errors=${x.pageErrors.length}`)
const failures = results.filter(x => x.status !== 'ok' || x.pageErrors.length)
console.log('PHASE9_VISUAL_AUDIT',JSON.stringify({total:results.length,failures:failures.length,overflowCount:results.filter(x=>x.overflow>2).length,output}))
if (failures.length) process.exitCode=1
