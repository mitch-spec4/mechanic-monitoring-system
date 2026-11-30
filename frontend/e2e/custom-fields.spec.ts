import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 23: a custom field on jobs and a custom status, set on a job and used to filter the list.
test("a manager adds a custom field and a status, and uses them on a job", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Settings");
  const settings = page.locator(".settingsSection", { has: page.getByRole("heading", { name: "Custom fields and statuses" }) });
  const add = settings.locator(".customFieldAdd");
  await add.getByLabel("Kind").selectOption("choice");
  await add.getByLabel("Label").fill("Shift");
  await add.getByLabel("Choices").fill("Day, Night");
  await add.getByRole("button", { name: "Add field" }).click();
  await expect(settings.getByLabel("Name of Shift")).toBeVisible();
  await settings.getByLabel("New status").fill("Waiting for parts");
  await settings.getByRole("button", { name: "Add", exact: true }).click();
  await expect(settings.getByLabel("Name of Waiting for parts")).toBeVisible();

  // On a job: set the field.
  await goTo(page, "Jobs / Requests");
  await page.locator(".subPagePanel .titleLink").first().click();
  const details = page.locator(".customFieldsCard");
  await details.getByRole("button", { name: "Edit" }).click();
  await details.getByLabel(/Shift/).selectOption("Night");
  await details.getByRole("button", { name: "Save" }).click();
  await expect(details.locator(".customFieldList")).toContainText("Night");
  const title = await page.locator(".jobHero h1").textContent();

  // The jobs list filters by it.
  await goTo(page, "Jobs / Requests");
  await page.locator(".customFilters").getByLabel("Shift").selectOption("Night");
  await expect(page.locator(".subPagePanel .titleLink")).toHaveCount(1);
  await expect(page.locator(".subPagePanel .titleLink")).toHaveText(title ?? "");
  noErrors();
});
