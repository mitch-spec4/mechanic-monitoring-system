import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 22: ready-made rules, a new rule, and the log of what ran.
test("a manager switches on a rule and sees it run", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Automations");
  const rules = page.locator(".ruleList");
  await expect(rules.locator("li")).toHaveCount(3);
  await expect(rules).toContainText("Send the report on completion");

  await page.getByRole("button", { name: "New rule" }).click();
  const editor = page.locator(".ruleEditor");
  await editor.getByLabel("Name").fill("Tell me about new jobs");
  await editor.getByLabel("Message").fill("New job: {job}");
  await editor.getByRole("button", { name: "Save rule" }).click();
  await expect(rules.locator("li")).toHaveCount(4);

  // A job made through the API fires it; the log shows it ran.
  const token = (await page.context().cookies()).find((cookie) => cookie.name === "csrf_access_token")?.value ?? "";
  const created = await page.request.post("/api/jobs", { data: { title: "Automation check", description: "x" }, headers: { "X-CSRF-TOKEN": token } });
  expect(created.ok()).toBeTruthy();
  await goTo(page, "Dashboard");
  await goTo(page, "Automations");
  await expect(page.locator(".automationLog")).toContainText("Tell me about new jobs");

  // Leave the demo data as it was.
  const { job } = await created.json();
  await page.request.delete(`/api/jobs/${job.id}`, { headers: { "X-CSRF-TOKEN": token } });
  const rule = page.locator(".ruleList li", { hasText: "Tell me about new jobs" });
  await rule.getByRole("button", { name: "Delete Tell me about new jobs" }).click();
  await page.locator(".confirmDialog").getByRole("button", { name: "Delete" }).click();
  await expect(rules.locator("li")).toHaveCount(3);
  noErrors();
});
