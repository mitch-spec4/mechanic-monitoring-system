import { expect, test } from "@playwright/test";
import { failOnPageErrors, forget, signIn } from "./helpers";

// PR 17: a job with a lead and a crew, internal notes that @mention a colleague.
test.describe.configure({ mode: "serial" });

test("a manager puts a crew on a job and mentions them in a note", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "james@mechanicpro.test");
  await page.getByRole("button", { name: "Create job" }).click();
  const form = page.locator("form.form");
  await form.locator("input[name=title]").fill("Lift the standby generator");
  await form.locator("textarea[name=description]").fill("Needs two people and the hoist");
  await form.locator("select[name=mechanic_id]").selectOption({ label: "Amina Otieno" });
  await form.getByRole("button", { name: "Create & notify technician" }).click();
  await page.locator(".job", { hasText: "Lift the standby generator" }).locator(".titleLink").click();

  const crewCard = page.locator(".jobCard", { has: page.getByRole("heading", { name: "Crew" }) });
  await expect(crewCard).toContainText("Working with Amina Otieno");
  await crewCard.locator(".checkRow", { hasText: "Brian Kariuki" }).click();
  await crewCard.getByRole("button", { name: "Save crew" }).click();
  await expect(page.locator(".jobMeta")).toContainText("Amina Otieno (lead), Brian Kariuki");

  const history = page.locator(".jobCard", { has: page.getByRole("heading", { name: "History" }) });
  await expect(history).toContainText("added Brian Kariuki to the crew");
  await history.locator("input[name=note]").fill("Brian, bring the chain hoist");
  await history.locator(".mentionChip", { hasText: "@Brian Kariuki" }).click();
  await history.getByRole("button", { name: "Add note" }).click();
  await expect(history.locator("blockquote", { hasText: "bring the chain hoist" })).toBeVisible();
  noErrors();
});

test("a crew member sees the job and waits for the lead to start", async ({ page }) => {
  const noErrors = failOnPageErrors(page);
  await signIn(page, "brian@mechanicpro.test");
  const card = page.locator(".pendingJob", { hasText: "Lift the standby generator" });
  await expect(card.locator(".crewTag")).toHaveText("Crew");
  // The lead starts the job: a crew member only opens the worksheet.
  await expect(card.getByRole("button", { name: "Start work" })).toHaveCount(0);
  await card.getByRole("button", { name: "Worksheet" }).click();
  await expect(page.locator(".jobActions")).toContainText("You're on the crew. Amina Otieno starts the job");
  noErrors();

  // Leave the shared demo data as it was: the job would push others off the first page of lists.
  await forget(page);
  await signIn(page, "james@mechanicpro.test");
  const token = (await page.context().cookies()).find((cookie) => cookie.name === "csrf_access_token")?.value ?? "";
  const { jobs } = await (await page.request.get("/api/jobs")).json();
  for (const job of jobs.filter((item: { title: string }) => item.title === "Lift the standby generator")) {
    const response = await page.request.delete(`/api/jobs/${job.id}`, { headers: { "X-CSRF-TOKEN": token } });
    expect(response.ok(), await response.text()).toBeTruthy();
  }
});
