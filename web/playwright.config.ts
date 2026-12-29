import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { defineConfig, devices } from '@playwright/test'

const PORT = 8123
// Every worker reads this file, and only the first is to make a folder.
process.env.E2E_DATA_DIR ??= mkdtempSync(join(tmpdir(), 'ctb-stock-'))

/** The built interface, on a service of its own with made-up prices. */
export default defineConfig({
  testDir: 'e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  timeout: 20_000,
  reporter: process.env.CI ? [['github'], ['list']] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    ...devices['Desktop Chrome'],
    // The one that is installed, so there is none to download.
    channel: 'chrome',
    actionTimeout: 5_000,
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'python -m ctb_stock',
    cwd: '..',
    url: `http://127.0.0.1:${PORT}/api/session`,
    env: {
      CTB_STOCK_FEED: 'demo',
      CTB_STOCK_PORT: String(PORT),
      CTB_STOCK_DATA_DIR: process.env.E2E_DATA_DIR,
      CTB_STOCK_LOG_LEVEL: 'WARNING',
    },
  },
})
