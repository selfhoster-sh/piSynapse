// Settings screen regression tests (Playwright).
//
//   npx playwright test -c playwright.settings.config.js
//
// The API surface is stubbed from tests/ui/settings.fixture.json (a captured
// /config/settings payload), so these tests assert UI behaviour only and stay
// deterministic on a fresh database. Static files come from the webServer.
//
// Each case below is one of the failures found in the v1 audit:
//   1. the "model" page existed in the DOM but had no nav entry (18 of 40
//      controls unreachable without searching),
//   2. search only walked the server form, so appearance rows contradicted
//      the "no results" notice,
//   3. the shell collapsed to the legacy layout when /config/settings failed,
//   4. unsaved-change tracking did not exist,
//   5. no dialog semantics / live region for incoming messages.

const { test, expect } = require('@playwright/test');
const path = require('path');
const fs = require('fs');

const FIXTURE = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'settings.fixture.json'), 'utf8')
);

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ page }) => {
  // Stub the API: settings payload, identity, admin panels.
  await page.route(/\/config\/settings(\?|$)/, route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(FIXTURE) })
  );
  await page.route(/\/config(\?|$)/, route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
  );
  await page.route(/\/users\/me(\?|$)/, route =>
    route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ user: { name: 'tester', is_admin: true, is_approved: true } }),
    })
  );
  await page.route(/\/users(\?|$)/, route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"users":[]}' })
  );
  await page.route(/\/admin\/patterns\/review(\?|$)/, route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"patterns":[]}' })
  );
  await page.route(/\/admin\/audit\/overview(\?|$)/, route =>
    route.fulfill({ status: 200, contentType: 'application/json', body: '{"days":[]}' })
  );

  await page.addInitScript(() => {
    localStorage.setItem('ps_lang', 'tr');
    localStorage.setItem('ps_onboarded', '1');
    localStorage.setItem('ps_api_key', 'test-key');
  });
  await page.goto('/static/web.html', { waitUntil: 'networkidle' });
  await page.click('#settings-btn');
  await expect(page.locator('#settings-modal')).toHaveClass(/open/);
});

test('every settings page is reachable from the rail', async ({ page }) => {
  const expected = ['appearance', 'assistant', 'voice', 'connection', 'advanced', 'account'];
  const ids = await page.locator('#settings-nav .ps-nav-btn').evaluateAll(
    els => els.map(e => e.dataset.page)
  );
  for (const id of expected) expect(ids).toContain(id);

  for (const id of expected) {
    await page.click('#ps-tab-' + id);
    await expect(page.locator('#ps-page-' + id)).toBeVisible();
  }

  // Regression: v1 rendered Advanced/Other into a "model" page with no nav
  // entry, leaving most controls unreachable except through search.
  const settingsRows = await page.locator('#settings-main .ps-row').count();
  expect(settingsRows).toBeGreaterThan(30);
});

test('search covers local appearance rows and never contradicts itself', async ({ page }) => {
  await page.fill('#settings-search', 'cam');
  await page.waitForTimeout(200);

  const visible = page.locator('#settings-main .ps-row:not([hidden])');
  await expect(visible).toHaveCount(1);
  await expect(visible.first()).toContainText('Cam Efekti');
  await expect(page.locator('#ps-search-empty')).toBeHidden();
});

test('search reports zero results honestly', async ({ page }) => {
  await page.fill('#settings-search', 'zzzzqqq');
  await page.waitForTimeout(200);
  await expect(page.locator('#settings-main .ps-row:not([hidden])')).toHaveCount(0);
  await expect(page.locator('#ps-search-empty')).toBeVisible();
});

test('dirty tracking marks the row, the rail and the save button', async ({ page }) => {
  await expect(page.locator('#settings-save-btn')).toBeDisabled();

  await page.click('#ps-tab-assistant');
  const slider = page.locator('#si-LLM_TEMPERATURE');
  await slider.evaluate(el => {
    el.value = String(parseFloat(el.max) * 0.9);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });

  await expect(page.locator('#settings-save-btn')).toBeEnabled();
  await expect(page.locator('#settings-dirty-note')).toBeVisible();
  await expect(page.locator('.ps-nav-btn.has-dirty')).toHaveCount(1);
  await expect(page.locator('.ps-row.dirty')).toHaveCount(1);
});

test('a failed settings load keeps the shell usable and offers a retry', async ({ page }) => {
  // Close, break the endpoint, reopen: the rail must survive and a retry must
  // be offered instead of collapsing to the legacy layout (the v1 bug).
  await page.keyboard.press('Escape');
  await expect(page.locator('#settings-modal')).not.toHaveClass(/open/);

  await page.unroute(/\/config\/settings(\?|$)/);
  await page.route(/\/config\/settings(\?|$)/, route =>
    route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"offline"}' })
  );
  await page.click('#settings-btn');
  await expect(page.locator('#ps-banner')).toBeVisible();
  const navCount = await page.locator('#settings-nav .ps-nav-btn').count();
  expect(navCount).toBeGreaterThanOrEqual(6);
  await expect(page.locator('#ps-page-appearance')).toBeVisible();
  await expect(page.locator('#ps-banner [data-ps-action="retry"]')).toBeVisible();
});

test('Escape closes the dialog', async ({ page }) => {
  await page.keyboard.press('Escape');
  await expect(page.locator('#settings-modal')).not.toHaveClass(/open/);
});

test('the shell is accessible: log region, labelled controls', async ({ page }) => {
  const messages = page.locator('#messages');
  await expect(messages).toHaveAttribute('role', 'log');
  await expect(messages).toHaveAttribute('aria-live', 'polite');
  await expect(page.locator('#settings-btn')).toHaveAttribute('aria-label', 'Ayarlar');
  await expect(page.locator('#settings-search')).toHaveAttribute('aria-label', /ara/i);
});
