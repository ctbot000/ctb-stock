import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, test as base } from '@playwright/test'

/** Fails on anything that goes wrong out of sight, such as what the content security policy blocks. */
const test = base.extend<{ quiet: string[] }>({
  quiet: [
    async ({ page }, use) => {
      const problems: string[] = []
      page.on('pageerror', (error) => problems.push(String(error)))
      page.on('console', (message) => {
        // Refusals that a test asks for are logged as well.
        if (message.type() === 'error' && !/status of 4\d\d/.test(message.text())) problems.push(message.text())
      })
      await use(problems)
      expect(problems).toEqual([])
    },
    { auto: true },
  ],
})

const PASSWORD = 'a long enough one'
let made = 0

/** Opens an account, on the page for it. */
async function openAccount(page: Page) {
  const name = `tester ${process.pid} ${++made}`
  await page.getByRole('radio', { name: 'New account' }).check()
  await page.getByLabel('Name').fill(name)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Open the account' }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
  return name
}

const ticket = (page: Page) => page.getByRole('region', { name: 'Trade', exact: true })

test('a visitor sees prices, forecasts and how good those are', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('the companies and their prices are made up')).toBeVisible()
  const row = page.getByRole('row', { name: /Larkspur Robotics/ })
  await expect(row).toContainText('$')
  // Anywhere on the row will do.
  await row.getByRole('cell').first().click()
  await expect(page.getByRole('heading', { name: 'Larkspur Robotics' })).toBeVisible()
  await expect(page.locator('.price-chart canvas').first()).toBeVisible()
  const forecasts = page.getByRole('region', { name: 'Where it may close' })
  await expect(forecasts.getByRole('row', { name: /^(Next day|A week|A month)/ })).toHaveCount(3)
  await expect(page.getByRole('region', { name: 'How far to trust it' })).toContainText('for a goal of 80%')
  await expect(page.getByRole('region', { name: 'If you had traded on it' })).toContainText('Just holding on')
  await expect(ticket(page)).toContainText('Sign in to trade')
})

test('buying, selling and starting over', async ({ page }) => {
  await page.goto('/stocks/000002')
  await ticket(page).getByRole('link', { name: 'Sign in to trade' }).click()
  await openAccount(page)
  // Back where it was needed.
  await expect(page.getByRole('heading', { name: 'Gureum Motors' })).toBeVisible()

  await ticket(page).getByRole('button', { name: 'Max' }).click()
  await ticket(page).getByRole('button', { name: /^Buy [\d,]+ shares$/ }).click()
  await expect(ticket(page).getByRole('status')).toContainText(/Bought [\d,]+ shares at ₩/)
  await expect(ticket(page)).toContainText(/You hold [\d,]+ at ₩/)

  await ticket(page).getByRole('radio', { name: 'Sell' }).check()
  await ticket(page).getByRole('button', { name: '50%' }).click()
  await ticket(page).getByRole('button', { name: /^Sell [\d,]+ shares$/ }).click()
  await expect(ticket(page).getByRole('status')).toContainText(/Sold [\d,]+ shares at ₩/)

  await ticket(page).getByRole('radio', { name: 'Limit' }).check()
  await ticket(page).getByLabel('Limit price').fill('99999999')
  await ticket(page).getByLabel('Shares').fill('1')
  await ticket(page).getByRole('button', { name: 'Sell 1 share' }).click()
  await expect(ticket(page).getByRole('status')).toContainText('It waits for its price')
  const orders = page.getByRole('region', { name: 'Your orders' })
  await expect(orders.getByRole('row')).toHaveCount(4)
  await orders.getByRole('button', { name: 'Cancel the order for Gureum Motors' }).click()
  await expect(orders).toContainText('Cancelled')

  await page.getByRole('link', { name: 'Portfolio' }).click()
  const korea = page.getByRole('region', { name: 'Korea' })
  await expect(korea.getByRole('row', { name: /Gureum Motors/ })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Past orders' }).getByRole('row')).toHaveCount(4)

  await page.getByRole('button', { name: 'Start over…' }).click()
  await page.getByRole('button', { name: 'Keep it' }).click()
  await expect(korea.getByRole('row', { name: /Gureum Motors/ })).toBeVisible()
  await page.getByRole('button', { name: 'Start over…' }).click()
  await page.getByRole('button', { name: 'Delete and start over' }).click()
  await expect(korea).toContainText('No shares are held here.')
  await expect(korea.locator('.worth strong')).toHaveText('₩10,000,000')
})

test('orders that cannot be are explained', async ({ page }) => {
  await page.goto('/sign-in')
  await openAccount(page)
  await page.goto('/stocks/MARI')
  await ticket(page).getByLabel('Shares').fill('900000')
  await ticket(page).getByRole('button', { name: 'Buy 900,000 shares' }).click()
  await expect(ticket(page).getByRole('status')).toContainText(/This comes to \$[\d,.]+ with fees, and there is \$10,000.00/)
  await ticket(page).getByRole('radio', { name: 'Stop' }).check()
  await ticket(page).getByLabel('Stop price').fill('0.01')
  await ticket(page).getByRole('button', { name: 'Buy 900,000 shares' }).click()
  await expect(ticket(page).getByRole('status')).toContainText('A stop to buy has to be above the current price.')
})

test('the watchlist is the reader’s own', async ({ page }) => {
  await page.goto('/sign-in')
  await openAccount(page)
  await page.goto('/stocks/UMBR')
  await page.getByRole('button', { name: 'Watching' }).click()
  await expect(page.getByRole('button', { name: 'Watch', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Market' }).click()
  const watchlist = page.getByRole('region', { name: 'Your watchlist' })
  await expect(watchlist.getByRole('link', { name: 'Quillfeather Media' })).toBeVisible()
  await expect(watchlist.getByRole('link', { name: 'Umbermoor Energy' })).toHaveCount(0)
})

test('signing out and in', async ({ page }) => {
  await page.goto('/portfolio')
  // An account is needed for that, and it goes on from there.
  const name = await openAccount(page)
  await expect(page.getByRole('heading', { name: 'Portfolio' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('link', { name: 'Sign in' })).toBeVisible()
  await page.getByRole('link', { name: 'Portfolio' }).click()

  await page.getByLabel('Name').fill(name)
  await page.getByLabel('Password').fill('not the right one')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('status')).toHaveText('The name or the password is wrong.')
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Portfolio' })).toBeVisible()
})

test('finding a stock with the keyboard', async ({ page }) => {
  await page.goto('/')
  const search = page.getByRole('combobox', { name: 'Find a stock' })
  await search.fill('quil')
  await expect(page.getByRole('option')).toHaveText(/Quillfeather Media/)
  await search.press('Enter')
  await expect(page).toHaveURL(/\/stocks\/QUIL$/)
  await expect(search).toHaveValue('')

  await search.fill('m')
  await expect(page.getByRole('option').nth(1)).toBeVisible()
  const second = await page.getByRole('option').nth(1).locator('span').textContent()
  await search.press('ArrowDown')
  await search.press('Enter')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(second!)

  await search.fill('zzz')
  await expect(page.getByText('Nothing found for “zzz”')).toBeVisible()
})

test('addresses that lead nowhere say so', async ({ page }) => {
  await page.goto('/stocks/NONE')
  await expect(page.getByText('There is no stock with the symbol NONE.')).toBeVisible()
  await page.goto('/elsewhere')
  await expect(page.getByRole('heading', { name: 'There is no such page' })).toBeVisible()
})

test('every page is accessible in light and dark, and fits a small phone', async ({ page }) => {
  test.slow()
  await page.goto('/stocks/LARK')
  await ticket(page).getByRole('link', { name: 'Sign in to trade' }).click()
  const audit = async (what: string) => {
    for (const colorScheme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme })
      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)]), `${what}, ${colorScheme}`).toEqual([])
    }
    for (const width of [320, 768, 1280]) {
      await page.setViewportSize({ width, height: 800 })
      // The charts follow a moment later.
      const beyond = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      await expect.poll(beyond, `${what}, ${width} pixels wide`).toBe(0)
    }
  }
  await audit('signing in')
  await openAccount(page)
  await ticket(page).getByLabel('Shares').fill('3')
  await ticket(page).getByRole('button', { name: 'Buy 3 shares' }).click()
  await expect(page.getByRole('region', { name: 'Your orders' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'If you had traded on it' })).toBeVisible()
  for (const table of ['Prices as a table', 'Both as a table']) await page.getByText(table).click()
  await audit('a stock')
  await page.goto('/portfolio')
  await expect(page.getByRole('row', { name: /Larkspur Robotics/ }).first()).toBeVisible()
  await audit('the portfolio')
  await page.goto('/')
  await expect(page.getByRole('row', { name: /Larkspur Robotics/ })).toBeVisible()
  await audit('the market')
})
