import { expect, test } from "@playwright/test";
import { failOnPageErrors, signIn } from "./helpers";

// PR 19: an hour meter on the compressor, its readings, and a service planned by reading.
test("a manager records a meter reading, and a lower one is refused", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await page.locator(".customer-card", { hasText: "Kenya Motors" }).click();
  await page.locator(".machineCard", { hasText: "Compressor C-55" }).getByRole("button", { name: "Compressor C-55", exact: true }).click();
  const equipment = page.locator(".equipmentPage");
  await expect(equipment.locator("h1")).toHaveText("Compressor C-55");

  const meters = equipment.locator(".jobCard", { has: page.getByRole("heading", { name: "Meters" }) });
  const hours = meters.locator(".meterList > li", { hasText: "Running hours" });
  await expect(hours.locator(".meterHead small")).toContainText("3,180 hours");
  await expect(hours.locator(".readingChart .readingDot")).toHaveCount(4);

  const plans = equipment.locator(".planRow", { hasText: "500-hour service" });
  await expect(plans).toContainText("Every 500 hours (Running hours)");
  await expect(plans).toContainText("3,500 hours");

  // Below the 10% before the next service: saved, no job yet.
  await hours.getByLabel("New reading (hours)").fill("3300");
  await hours.getByRole("button", { name: "Save reading" }).click();
  await expect(hours.locator(".meterHead small")).toContainText("3,300 hours");
  await expect(plans.locator(".planState")).toHaveText("Scheduled");

  await hours.getByLabel("New reading (hours)").fill("100");
  await hours.getByRole("button", { name: "Save reading" }).click();
  await expect(hours.locator(".error")).toContainText("lower than the last one");
  noErrors();
});
