import { expect, test } from "@playwright/test";
import { failOnPageErrors, forget, openPage, signIn } from "./helpers";

test.describe.configure({ mode: "serial" });

test("a quote is written, approved by the customer, invoiced and paid in two parts", async ({ page }) => {
  const noErrors = failOnPageErrors(page);

  // The manager sets the tax and how customers pay, then writes and sends a quote.
  await signIn(page, "james@mechanicpro.test");
  await openPage(page, "Invoices");
  await page.getByRole("tab", { name: "Tax and terms" }).click();
  await page.getByLabel("Tax name").fill("VAT");
  await page.getByLabel("Tax rate (%)").fill("16");
  await page.getByLabel("How customers pay you").fill("Paybill 123456");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved")).toBeVisible();

  await page.getByRole("tab", { name: "Quotes" }).click();
  await page.getByRole("button", { name: "New quote" }).click();
  await page.getByLabel("Customer").selectOption({ label: "ABC Engineering" });
  await page.getByLabel("Description").fill("Pump service");
  await page.getByLabel("Qty").fill("2");
  await page.getByLabel("Price").fill("1500");
  await page.getByRole("button", { name: "Save draft" }).click();
  await page.getByRole("button", { name: /QUO-\d+/ }).first().click();
  await expect(page.getByRole("heading", { name: /Quote QUO-\d+/ })).toContainText("Draft");
  await expect(page.getByText("3,480")).toBeVisible(); // 3,000 plus 16%
  await page.getByRole("button", { name: "Send to customer" }).click();
  await expect(page.getByRole("heading", { name: /Quote QUO-\d+/ })).toContainText("Sent");

  // The customer sees it and approves with their name.
  await forget(page);
  await signIn(page, "abc@example.com");
  await openPage(page, "Invoices");
  await page.getByRole("tab", { name: "Quotes" }).click();
  await page.getByRole("button", { name: /QUO-\d+/ }).first().click();
  await expect(page.getByRole("button", { name: "Send to customer" })).toHaveCount(0);
  await page.getByLabel("Your name").fill("Grace Wanjiru");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: /Quote QUO-\d+/ })).toContainText("Approved");

  // The manager makes the invoice from it, issues it and records two payments.
  await forget(page);
  await signIn(page, "james@mechanicpro.test");
  await openPage(page, "Invoices");
  await page.getByRole("tab", { name: "Quotes" }).click();
  await page.getByRole("button", { name: /QUO-\d+/ }).first().click();
  await page.getByRole("button", { name: "Make an invoice" }).click();
  await page.getByRole("button", { name: "Issue invoice" }).click();
  await expect(page.getByRole("heading", { name: /Invoice INV-\d+/ })).toContainText("Unpaid");
  await expect(page.getByText("Paybill 123456")).toBeVisible();
  await page.getByLabel("Amount").fill("1000");
  await page.getByLabel("Reference").fill("QK12345");
  const sent = page.waitForResponse((response) => response.url().includes("/payments") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Record payment" }).click();
  const answer = await sent; // says why, in the log, if a browser's payment is refused
  const reply = await answer.json();
  expect(answer.status(), JSON.stringify(reply)).toBe(201);
  try {
    await expect(page.getByRole("heading", { name: /Invoice INV-\d+/ })).toContainText("Partly paid");
  } catch (problem) {
    // What the server said and what the page shows, for a browser that can't be watched.
    const shown = (await page.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 1800);
    throw new Error(`server says ${reply.invoice?.payment_status}; page shows: ${shown}`, { cause: problem });
  }
  await expect(page.getByText("Balance due: KSh 2,480")).toBeVisible();
  // The same reference can't be entered twice.
  await page.getByLabel("Amount").fill("100");
  await page.getByLabel("Reference").fill("QK12345");
  await page.getByRole("button", { name: "Record payment" }).click();
  await expect(page.getByText("This reference was already recorded.")).toBeVisible();
  await page.getByLabel("Amount").fill("2480");
  await page.getByLabel("Reference").fill("QK99999");
  await page.getByRole("button", { name: "Record payment" }).click();
  await expect(page.getByRole("heading", { name: /Invoice INV-\d+/ })).toContainText("Paid");

  // The customer sees the paid invoice and its receipts.
  await forget(page);
  await signIn(page, "abc@example.com");
  await openPage(page, "Invoices");
  await page.getByRole("button", { name: /INV-\d+/ }).first().click();
  await expect(page.getByRole("heading", { name: /Invoice INV-\d+/ })).toContainText("Paid");
  await expect(page.getByRole("button", { name: "Receipt" })).toHaveCount(2);
  await expect(page.getByRole("button", { name: "Record payment" })).toHaveCount(0);
  noErrors();
});
