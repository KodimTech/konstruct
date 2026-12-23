// What `checks.js` imports as 'qa': Playwright's own test and expect, plus what makes a check count as proof.
const { test: base, expect: playwrightExpect } = require('@playwright/test')

const HOLD = 1000 // ms the video rests on the proof, so a person can read it
let asserted = 0

const counted = (expect) =>
  new Proxy(expect, {
    apply(target, self, args) {
      asserted++
      return Reflect.apply(target, self, args)
    },
    get(target, name) {
      if (name === 'soft' || name === 'poll') return counted(target[name])
      if (name === 'configure' || name === 'extend') return (...args) => counted(target[name](...args)) // they give another expect
      return target[name]
    },
  })
const expect = counted(playwrightExpect)

// Bring the element to the middle of the video, outline it, and rest there.
async function show(locator) {
  // An animation, so the page's own styles come back untouched.
  await locator.evaluate((element, ms) => {
    element.scrollIntoView({ block: 'center', inline: 'center' })
    element.animate({ outline: Array(2).fill('4px solid #e11d48'), outlineOffset: Array(2).fill('3px') }, ms)
  }, HOLD)
  await locator.page().waitForTimeout(HOLD)
}

const test = base.extend({
  proof: [
    async ({ page }, use, info) => {
      asserted = 0
      await use()
      info.annotations.push({ type: 'url', description: page.url() })
      try {
        await page.waitForTimeout(HOLD)
        const path = info.outputPath('page.png') // Playwright's own come in any order when there are more tabs
        await page.screenshot({ path })
        info.attachments.push({ name: 'screenshot', path, contentType: 'image/png' })
      } catch {
        // the page may have crashed or closed itself
      }
      if (!asserted && info.status === 'passed') throw new Error('the check proves nothing: it never calls expect()')
    },
    { auto: true },
  ],
})

module.exports = { test, expect, show }
