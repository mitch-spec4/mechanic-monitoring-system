import { expect, test } from "@playwright/test";
import { failOnPageErrors, forget, openPage, signIn } from "./helpers";

test.describe.configure({ mode: "serial" });

test("only the platform's owners see the Platform page, and they can suspend and reactivate a company", async ({ page }) => {
  const noErrors = failOnPageErrors(page);

  // The spare company's manager signs in once, so this browser is remembered for them.
  await signIn(page, "spare@mechanicpro.test");
  await forget(page);

  // An ordinary manager has no such page.
  await signIn(page, "james@mechanicpro.test");
  await expect(page.locator('.sidebarLink[data-page="Platform"]')).toHaveCount(0);

  await forget(page);
  await signIn(page, "owner@mechanicpro.test");
  await openPage(page, "Platform");
  await expect(page.getByText("Companies").first()).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: /^DK Engineering(?! ·)/ })).toBeVisible();
  await page.getByLabel("Search by name").fill("Spare");
  const row = page.getByRole("listitem").filter({ hasText: "Spare Engineering" });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Suspend" }).click();
  await page.getByLabel("Reason").fill("Unpaid for 90 days");
  await page.locator("form.platformAsk").getByRole("button", { name: "Suspend" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Spare Engineering" })).toContainText("Suspended: Unpaid for 90 days");

  // Their people can't sign in while it lasts.
  await forget(page);
  await signIn(page, "spare@mechanicpro.test").catch(() => {}); // the app never appears: that's the point
  await expect(page.getByText("This company's account is suspended. Contact support.")).toBeVisible();

  // Reactivated, they can.
  await forget(page);
  await signIn(page, "owner@mechanicpro.test");
  await openPage(page, "Platform");
  await page.getByLabel("Search by name").fill("Spare");
  await page.getByRole("listitem").filter({ hasText: "Spare Engineering" }).getByRole("button", { name: "Reactivate" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Spare Engineering" })).toContainText("Active");
  await forget(page);
  await signIn(page, "spare@mechanicpro.test");
  noErrors();
});
