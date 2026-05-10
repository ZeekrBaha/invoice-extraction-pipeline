const { chromium } = require('@playwright/test');
const BASE = 'http://127.0.0.1:8099';

async function submit(page, text) {
  return page.evaluate(async ({ base, text }) => {
    const r = await fetch(`${base}/pipeline/text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenant_id: 'tenant_a', uploaded_by: 'user_1', filename: 'inv.txt', text }),
    });
    return r.json();
  }, { base: BASE, text });
}

async function run() {
  const browser = await chromium.launch({ headless: false, slowMo: 800 });
  const page = await browser.newPage();
  await page.setViewportSize({ width: 1280, height: 800 });

  // Load the base URL first so page.evaluate can fetch from same origin
  await page.goto(BASE + '/docs');
  await page.waitForLoadState('networkidle');

  // ── SCENE 1: Good invoice — auto-accepted ────────────────────────────────
  console.log('\n📄 SCENE 1: Submit a GOOD invoice (totals match)');
  const good = await submit(page, 'Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65');
  console.log(`   Status: ${good.status}`);   // expected: accepted

  await page.goto(`${BASE}/pipeline/runs/${good.extraction_run_id}`);
  await page.waitForLoadState('networkidle');
  console.log('   → Run status page (auto-accepted, no review needed)');
  await page.screenshot({ path: '/tmp/scene1_auto_accepted.png' });

  // ── SCENE 2: Bad invoice — needs review ──────────────────────────────────
  console.log('\n📄 SCENE 2: Submit a BAD invoice (totals DON\'T match → goes to review)');
  const bad = await submit(page, 'Invoice INV-1002\nSubtotal $49.99\nTax $4.00\nTotal Due $99.99');
  console.log(`   Status: ${bad.status}`);    // expected: queued_for_review

  await page.goto(`${BASE}/pipeline/runs/${bad.extraction_run_id}`);
  await page.waitForLoadState('networkidle');
  console.log('   → Run status page (needs_review — validation failed)');
  await page.screenshot({ path: '/tmp/scene2_needs_review.png' });

  // ── SCENE 3: Reviewer opens the Review UI ───────────────────────────────
  console.log('\n👩‍💼 SCENE 3: Reviewer opens the Review UI to fix the bad invoice');
  await page.goto(`${BASE}/review`);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: '/tmp/scene3a_review_empty.png' });

  // Type the run ID and load
  await page.locator('input').first().fill(bad.extraction_run_id);
  await page.locator('button:has-text("Load")').click();
  await page.waitForSelector('#field-list li', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1000);
  console.log('   → Review UI loaded the flagged field');
  await page.screenshot({ path: '/tmp/scene3b_field_flagged.png' });

  // ── SCENE 4: Reviewer edits the value ───────────────────────────────────
  console.log('\n✏️  SCENE 4: Reviewer corrects the total from $99.99 → $53.99');
  // Field is already selected (auto-selected on load) — edit the value directly
  const editBox = page.locator('#edit-value');
  await editBox.click({ clickCount: 3 });
  await editBox.fill('{"amount": 53.99, "currency": "$"}');
  // Change reason code
  await page.locator('#reason-code').selectOption({ index: 1 });
  await page.waitForTimeout(700);
  await page.screenshot({ path: '/tmp/scene4a_value_edited.png' });
  console.log('   → Value corrected in the edit box');

  // Submit the correction
  await page.locator('button:has-text("Submit edit")').click();
  await page.waitForTimeout(1200);
  console.log('   → Correction submitted');
  await page.screenshot({ path: '/tmp/scene4b_after_submit.png' });

  // ── SCENE 5: Metrics — see the pipeline health ──────────────────────────
  console.log('\n📊 SCENE 5: Check pipeline metrics');
  await page.goto(`${BASE}/metrics/operations`);
  await page.waitForLoadState('networkidle');
  const ops = JSON.parse(await page.locator('body').innerText().catch(() => '{}'));
  console.log(`   Total runs:      ${ops.total_runs}`);
  console.log(`   Auto-accepted:   ${(ops.automation_rate * 100).toFixed(0)}%`);
  console.log(`   Sent to review:  ${(ops.review_rate * 100).toFixed(0)}%`);
  await page.screenshot({ path: '/tmp/scene5_metrics.png' });

  console.log('\n✅ Demo complete. Keeping browser open for 12 seconds...');
  await page.waitForTimeout(12000);
  await browser.close();
}

run().catch(err => { console.error(err); process.exit(1); });
