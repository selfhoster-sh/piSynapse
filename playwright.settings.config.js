// @ts-check
// Settings-screen tests. Separate config from the stubbed e2e suite because
// these need the REAL /config/settings payload (row rendering is derived from
// it). Boots its own server on its own port with a throwaway DB, exactly like
// the e2e config — never touches the live instance or database.
const { defineConfig } = require('@playwright/test');
const os = require('os');
const path = require('path');

const PORT = 8781;

module.exports = defineConfig({
  testDir: './tests/ui',
  timeout: 30_000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    serviceWorkers: 'block',
    trace: 'off',
  },
  webServer: {
    command: `~/piSynapse/venv/bin/uvicorn main:app --host 127.0.0.1 --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/health`,
    timeout: 40_000,
    reuseExistingServer: false,
    env: {
      ...process.env,
      // Hermetic: a host .env with API_KEY set shows the login overlay
      // and blocks every settings click. Tests stub all API routes; boot keyless.
      API_KEY: '',
      // Hermetic: static asset bursts must not 429 the boot server.
      RATE_LIMIT_PUBLIC_RPM: '10000',
      RATE_LIMIT_RPM: '10000',
      DB_PATH: path.join(os.tmpdir(), `pisynapse-ui-${process.pid}.db`),
    },
  },
});
