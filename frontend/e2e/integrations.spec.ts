import { expect, test } from "@playwright/test";
import { confirmDialog, failOnPageErrors, goTo, signIn } from "./helpers";

// PR 26: an API key is shown once, works on /api/v1, and stops working when revoked.
test("an owner makes an API key, uses it, and revokes it", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "API & Integrations");
  const form = page.locator(".integrationForm").first();
  await form.getByLabel("Name").fill("ERP sync");
  await form.getByRole("button", { name: "Make API key" }).click();
  const once = page.locator(".onceBox");
  await expect(once).toContainText("Your new API key");
  const key = (await once.locator("code").textContent()) ?? "";
  expect(key).toMatch(/^mp_[0-9a-f]{8}_/);

  const ok = await page.request.get("/api/v1/jobs", { headers: { Authorization: `Bearer ${key}` } });
  expect(ok.status()).toBe(200);
  expect((await ok.json()).total).toBeGreaterThan(0);

  await page.locator(".ruleList li", { hasText: "ERP sync" }).getByRole("button", { name: "Revoke" }).click();
  await confirmDialog(page, "Revoke");
  await expect(page.locator(".ruleList li", { hasText: "ERP sync" })).toContainText("Revoked");
  const refused = await page.request.get("/api/v1/jobs", { headers: { Authorization: `Bearer ${key}` } });
  expect(refused.status()).toBe(401);
  noErrors();
});
