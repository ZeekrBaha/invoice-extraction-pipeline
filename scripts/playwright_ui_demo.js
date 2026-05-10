const { chromium } = require('@playwright/test');

const BASE = 'http://127.0.0.1:8099';

async function run() {
  const browser = await chromium.launch({ headless: false, slowMo: 700 });
  const page = await browser.newPage();
  page.setDefaultTimeout(15000);

  // ── Step 1: Open Swagger docs ────────────────────────────────────────────
  console.log('Step 1: Open Swagger docs...');
  await page.goto(`${BASE}/docs`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/01_swagger.png' });
  console.log('  -> screenshot: /tmp/01_swagger.png');

  // ── Step 2: Submit invoice via fetch in-page ─────────────────────────────
  console.log('Step 2: Submit Swift book as invoice via POST /pipeline/text...');
  const resp = await page.evaluate(async (base) => {
    const r = await fetch(`${base}/pipeline/text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tenant_id: 'tenant_a',
        uploaded_by: 'reviewer_1',
        filename: 'swift_book_invoice.txt',
        // Real text from the Swift PDF — treated as a "document" to extract from
        text: 'Invoice INV-SWIFT-001\nBook: Head First Swift\nSubtotal $49.99\nTax $4.00\nTotal Due $53.99',
      }),
    });
    return r.json();
  }, BASE);
  console.log('  Pipeline result:', JSON.stringify(resp));

  const runId = resp.extraction_run_id;
  const queuedForReview = resp.status === 'queued_for_review';

  // Also create one that's forced into review (bad total)
  console.log('Step 2b: Submit a mismatched-total invoice to force review queue...');
  const resp2 = await page.evaluate(async (base) => {
    const r = await fetch(`${base}/pipeline/text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tenant_id: 'tenant_a',
        uploaded_by: 'reviewer_1',
        filename: 'swift_book_bad_total.txt',
        text: 'Invoice INV-SWIFT-002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99',
      }),
    });
    return r.json();
  }, BASE);
  console.log('  Pipeline result:', JSON.stringify(resp2));
  const reviewRunId = resp2.extraction_run_id;

  // ── Step 3: Open Review UI ───────────────────────────────────────────────
  console.log(`Step 3: Navigate to Review UI...`);
  await page.goto(`${BASE}/review`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/02_review_blank.png' });
  console.log('  -> screenshot: /tmp/02_review_blank.png');

  // ── Step 4: Fill in the run ID ───────────────────────────────────────────
  console.log(`Step 4: Enter run ID ${reviewRunId}...`);
  const input = page.locator('input').first();
  await input.click();
  await input.fill(reviewRunId);
  await page.screenshot({ path: '/tmp/03_run_id_filled.png' });
  console.log('  -> screenshot: /tmp/03_run_id_filled.png');

  // Click the Load button
  const loadBtn = page.locator('button:has-text("Load")');
  await loadBtn.click();
  // Wait for fields to appear in the left panel
  await page.waitForSelector('#field-list li, li', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1200);
  await page.screenshot({ path: '/tmp/04_review_loaded.png' });
  console.log('  -> screenshot: /tmp/04_review_loaded.png');

  // ── Step 5: Click first field + keyboard shortcuts ──────────────────────
  console.log('Step 5: Click the first field in the list...');
  const listItem = page.locator('#field-list li').first();
  if (await listItem.count() > 0) {
    await listItem.click();
    await page.waitForTimeout(900);
    await page.screenshot({ path: '/tmp/05_field_selected.png' });
    console.log('  -> screenshot: /tmp/05_field_selected.png');
  }

  console.log('  Pressing A (approve) keyboard shortcut...');
  await page.keyboard.press('a');
  await page.waitForTimeout(900);
  await page.screenshot({ path: '/tmp/06_after_approve.png' });
  console.log('  -> screenshot: /tmp/06_after_approve.png');

  // ── Step 6: Check metrics/operations ────────────────────────────────────
  console.log('Step 6: Check /metrics/operations...');
  await page.goto(`${BASE}/metrics/operations`);
  await page.waitForLoadState('networkidle');
  const metricsText = await page.locator('body').innerText();
  console.log('  Metrics:', metricsText);
  await page.screenshot({ path: '/tmp/07_metrics_ops.png' });
  console.log('  -> screenshot: /tmp/07_metrics_ops.png');

  // ── Step 7: Check metrics/costs ─────────────────────────────────────────
  console.log('Step 7: Check /metrics/costs...');
  await page.goto(`${BASE}/metrics/costs`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/08_metrics_costs.png' });
  console.log('  -> screenshot: /tmp/08_metrics_costs.png');

  console.log('\nAll done! Keeping browser open for 10 seconds...');
  await page.waitForTimeout(10000);
  await browser.close();
}

run().catch(err => { console.error(err); process.exit(1); });
