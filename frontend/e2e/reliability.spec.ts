import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 20: the reliability report under Reports, and failure codes in Settings.
test("a manager reads the reliability report and downloads it", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Reports");
  const report = page.locator(".reliabilityReport");
  await expect(report.getByRole("heading", { name: "Reliability" })).toBeVisible();
  // The demo: the conveyor stopped twice in 90 days, and the pump is down now.
  await page.getByRole("button", { name: "Last 90 days" }).click();
  await expect(report.locator("table").first()).toContainText("Conveyor Line CL-4");
  const conveyor = report.locator("tr", { hasText: "Conveyor Line CL-4" });
  await expect(conveyor.locator("td").nth(1)).toHaveText("2");
  await expect(conveyor.locator("td").nth(4)).toHaveText("4 h");

  const download = page.waitForEvent("download");
  await report.getByRole("button", { name: "Excel" }).click();
  expect((await download).suggestedFilename()).toMatch(/^reliability-.*\.xlsx$/);
  noErrors();
});

test("a manager edits the failure codes", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Settings");
  const codes = page.locator(".settingsSection", { has: page.getByRole("heading", { name: "Failure codes" }) });
  await expect(codes.getByLabel("Name of Wear and tear")).toBeVisible();
  const causes = codes.locator(".codeGroup", { has: page.getByRole("heading", { name: "Cause" }) });
  await causes.getByLabel("Add to cause").fill("Rodents");
  await causes.getByRole("button", { name: "Add" }).click();
  await expect(causes.getByLabel("Name of Rodents")).toBeVisible();
  noErrors();
});
