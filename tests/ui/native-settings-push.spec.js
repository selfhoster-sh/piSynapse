// F4 regression: a native only-server client must push personal settings back
// to the server. Before the fix, _nativeApiRoute swallowed PATCH into the
// phone's ConfigStore and the server never saw any of it (one-way sync).
const { test, expect } = require('@playwright/test');
const path = require('path');
const fs = require('fs');

const FIXTURE = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'settings.fixture.json'), 'utf8')
);

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ page }) => {
  await page.addInitScript((payload) => {
    localStorage.setItem('ps_lang', 'tr');
    localStorage.setItem('ps_onboarded', '1');
    localStorage.setItem('ps_api_key', 'test-key');
    const local = {};
    const plugin = new Proxy({}, {
      get(_target, name) {
        if (name === 'configGet') return async () => payload;
        if (name === 'configSet') return async ({ values }) => { Object.assign(local, values || {}); return { ok: true }; };
        return async () => ({ ok: true, settings: {}, value: '' });
      },
    });
    window.Capacitor = { Plugins: { PiSynapse: plugin } };
  }, FIXTURE);
  await page.goto('/static/app.html', { waitUntil: 'networkidle' });
});

test('native only-server save pushes personal keys to /config/my-settings', async ({ page }) => {
  const pushed = [];
  await page.route(/\/config\/my-settings(\?|$)/, async route => {
    pushed.push(JSON.parse(route.request().postData() || '{}'));
    await route.fulfill({ status: 200, contentType: 'application/json',
      body: '{"ok":true,"updated":["DEFAULT_CITY"]}' });
  });

  await page.evaluate(() => { _serverMode = 'only-server'; });
  await page.click('#settings-btn');
  await page.click('#ps-tab-assistant');
  const city = page.locator('#si-DEFAULT_CITY');
  await city.fill('Bergama');
  await city.dispatchEvent('change');
  await page.click('#settings-save-btn');

  await expect.poll(() => pushed.length).toBe(1);
  expect(pushed[0].values.DEFAULT_CITY).toBe('Bergama');
  expect(pushed[0].values).not.toHaveProperty('LLM_MODEL');
});

test('native only-phone save does not hit the server', async ({ page }) => {
  let calls = 0;
  await page.route(/\/config\/my-settings(\?|$)/, async route => {
    calls++;
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"updated":[]}' });
  });

  await page.evaluate(() => { _serverMode = 'only-phone'; });
  await page.click('#settings-btn');
  await page.click('#ps-tab-assistant');
  const city = page.locator('#si-DEFAULT_CITY');
  await city.fill('Bergama');
  await city.dispatchEvent('change');
  await page.click('#settings-save-btn');
  await page.waitForTimeout(400);
  expect(calls).toBe(0);
});
