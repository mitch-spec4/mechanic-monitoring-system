import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 24: an owner adds a branch, moves a technician into it, looks at that branch only, and
// puts everything back.
test("an owner adds a branch, moves a technician and switches to it", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Branches");
  const branches = page.locator(".branches");
  await expect(branches.getByLabel("Name of Main branch")).toHaveValue("Main branch");
  await branches.getByLabel("New branch").fill("Mombasa");
  await branches.getByRole("button", { name: "Add branch" }).click();
  await expect(branches.getByLabel("Name of Mombasa")).toBeVisible();

  const brian = branches.locator(".branchAssign label", { hasText: "Brian Kariuki" });
  await brian.locator("select").selectOption({ label: "Mombasa" });
  const row = branches.locator(".branchTable").first().locator("tr", { has: page.getByLabel("Name of Mombasa") });
  await expect(row.locator("td").nth(1)).toHaveText("1");

  // Looking at Mombasa only: its one technician, and none of Main's jobs.
  await page.locator(".branchSwitcher select").selectOption({ label: "Mombasa" });
  // The app reloads to look at that branch.
  await expect(page.locator(".branchSwitcher select")).toHaveValue(/\d+/);
  await goTo(page, "Technicians");
  await expect(page.locator(".subPagePanel")).toContainText("Brian Kariuki");
  await expect(page.locator(".subPagePanel")).not.toContainText("Mitch Kamau");

  // Back to every branch, and as it was.
  await page.locator(".branchSwitcher select").selectOption({ label: "All branches" });
  await expect(page.locator(".branchSwitcher select")).toHaveValue("");
  await expect(page.locator(".sidebarLink", { hasText: "Branches" })).toBeVisible();
  await goTo(page, "Branches");
  await branches.locator(".branchAssign label", { hasText: "Brian Kariuki" }).locator("select").selectOption({ label: "Main branch" });
  await expect(row.locator("td").nth(1)).toHaveText("0");
  await row.getByRole("button", { name: "Delete Mombasa" }).click();
  await page.locator(".confirmDialog").getByRole("button", { name: "Delete" }).click();
  await expect(branches.getByLabel("Name of Mombasa")).toHaveCount(0);
  noErrors();
});
