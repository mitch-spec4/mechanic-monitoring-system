import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 25: a manager switches text messages on and sees the month's use (log mode: nothing is sent).
test("a manager switches text messages on and off", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await goTo(page, "Settings");
  const section = page.locator(".settingsSection", { has: page.getByRole("heading", { name: "Text messages" }) });
  await expect(section).toContainText("0 of 1000 this month");
  await expect(section).toContainText("Not set up to send yet");
  const toggle = section.getByLabel("Send text messages to customers");
  await toggle.check();
  await expect(page.locator(".toast").filter({ hasText: "Text messages switched on" })).toBeVisible();
  await toggle.uncheck();
  await expect(page.locator(".toast").filter({ hasText: "Text messages switched off" })).toBeVisible();
  noErrors();
});
