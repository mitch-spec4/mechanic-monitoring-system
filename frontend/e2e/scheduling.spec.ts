import { expect, test } from "@playwright/test";
import { failOnPageErrors, goTo, signIn } from "./helpers";

// PR 21: suggestions on a job, skills on a technician, and moving a job on the week's schedule.
test.describe.configure({ mode: "serial" });

test("a manager sees suggested technicians and moves a job on the schedule", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  // A conveyor job needs Conveyors and Welding: only Brian has both.
  await page.getByRole("button", { name: "Create job" }).click();
  const form = page.locator("form.form");
  // The service first: picking it fills in the title and description.
  await form.locator("select[name=service_id]").selectOption({ label: "Conveyor belt replacement" });
  await form.locator("input[name=title]").fill("Re-weld conveyor frame");
  await form.locator("textarea[name=description]").fill("Cracked weld on the frame");
  await form.locator("input[name=due_date]").fill(new Date().toISOString().slice(0, 10));
  await form.getByRole("button", { name: /Create/ }).click();
  await page.locator(".job", { hasText: "Re-weld conveyor frame" }).locator(".titleLink").click();

  const suggested = page.locator(".jobCard", { has: page.getByRole("heading", { name: "Suggested technicians" }) });
  await expect(suggested).toContainText("Needs: Conveyors, Welding");
  await expect(suggested.locator(".suggestionList li").first()).toContainText("Brian Kariuki");
  await expect(suggested.locator(".suggestionList li").first()).toContainText("Has every skill needed");
  await suggested.locator(".suggestionList li", { hasText: "Brian Kariuki" }).getByRole("button", { name: "Assign" }).click();
  await expect(suggested.locator(".suggestionList li", { hasText: "Brian Kariuki" })).toContainText("Assigned");

  await goTo(page, "Schedule");
  const schedule = page.locator(".schedule");
  const card = schedule.locator(".scheduleJob", { hasText: "Re-weld conveyor frame" });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Move Re-weld conveyor frame a day later" }).click();
  await expect(page.locator(".toast").filter({ hasText: "Re-weld conveyor frame moved to" })).toBeVisible();
  noErrors();

  // Leave the shared demo data as it was.
  const token = (await page.context().cookies()).find((cookie) => cookie.name === "csrf_access_token")?.value ?? "";
  const { jobs } = await (await page.request.get("/api/jobs")).json();
  for (const job of jobs.filter((item: { title: string }) => item.title === "Re-weld conveyor frame")) {
    const response = await page.request.delete(`/api/jobs/${job.id}`, { headers: { "X-CSRF-TOKEN": token } });
    expect(response.ok(), await response.text()).toBeTruthy();
  }
});
