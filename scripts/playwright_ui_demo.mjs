import { chromium } from '@playwright/test';

const BASE = 'http://127.0.0.1:8099';

async function run() {
  const browser = await chromium.launch({ headless: false, slowMo: 600 });
  const page = await browser.newPage();
  page.setDefaultTimeout(15000);

  // ── Step 1: Submit PDF text via Swagger UI ──────────────────────────────
  console.log('Step 1: Open Swagger docs and submit pipeline/text request...');
  await page.goto(`${BASE}/docs`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/01_swagger.png' });

  // ── Step 2: Submit invoice via API directly, get run ID ─────────────────
  console.log('Step 2: POST /pipeline/text with Swift book "invoice"...');
  const resp = await page.evaluate(async (base) => {
    const r = await fetch(`${base}/pipeline/text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tenant_id: 'tenant_a',
        uploaded_by: 'reviewer_1',
        filename: 'swift_book.txt',
        text: 'Invoice INV-SWIFT-002\nSubtotal $49.99\nTax $4.00\nTotal Due $53.99',
      }),
    });
    return r.json();
  }, BASE);
  console.log('Pipeline result:', JSON.stringify(resp, null, 2));

  const runId = resp.extraction_run_id;
  if (!runId) throw new Error('No extraction_run_id returned');

  // ── Step 3: Open Review UI ───────────────────────────────────────────────
  console.log(`Step 3: Open review UI with run ID ${runId}...`);
  await page.goto(`${BASE}/review`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/02_review_blank.png' });

  // Fill in the run ID input and load
  const input = page.locator('input[type="text"], input[placeholder*="run"], input[placeholder*="Run"], input#run-id, input').first();
  await input.fill(runId);
  await page.screenshot({ path: '/tmp/03_review_id_filled.png' });

  // Click Load button (or press Enter)
  const loadBtn = page.locator('button:has-text("Load"), button:has-text("load"), button[type="submit"]').first();
  if (await loadBtn.count() > 0) {
    await loadBtn.click();
  } else {
    await input.press('Enter');
  }

  await page.waitForTimeout(1500);
  await page.screenshot({ path: '/tmp/04_review_loaded.png' });
  console.log('Review UI loaded with fields.');

  // ── Step 4: Interact with the first field ───────────────────────────────
  console.log('Step 4: Click first field in the review panel...');
  const fieldItem = page.locator('[data-field], .field-item, li, .field').first();
  if (await fieldItem.count() > 0) {
    await fieldItem.click();
    await page.waitForTimeout(800);
    await page.screenshot({ path: '/tmp/05_field_selected.png' });
  }

  // ── Step 5: Try editing the value ───────────────────────────────────────
  console.log('Step 5: Try pressing "N" (next) and "A" (approve) shortcuts...');
  await page.keyboard.press('n');
  await page.waitForTimeout(500);
  await page.screenshot({ path: '/tmp/06_after_N.png' });

  await page.keyboard.press('a');
  await page.waitForTimeout(800);
  await page.screenshot({ path: '/tmp/07_after_A.png' });

  // ── Step 6: Check metrics ────────────────────────────────────────────────
  console.log('Step 6: Check /metrics/operations...');
  await page.goto(`${BASE}/metrics/operations`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/08_metrics.png' });
  const metricsText = await page.locator('body').innerText();
  console.log('Operations metrics:', metricsText);

  console.log('\nAll screenshots saved to /tmp/0*.png');
  console.log('Done! Keeping browser open for 8 seconds...');
  await page.waitForTimeout(8000);
  await browser.close();
}

run().catch(err => { console.error(err); process.exit(1); });
