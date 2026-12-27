import { test } from "@playwright/test";
import { forget, signIn } from "./helpers";
test("the sign-in page after signing out", async ({ page }) => {
  const secs = Number(process.env.SECS || 300); test.setTimeout((secs + 120) * 1000);
  let log: string[] = []; const t0 = Date.now(), at = () => ((Date.now() - t0) / 1000).toFixed(2);
  page.on("console", (m) => log.push(`${at()} console ${m.type()}: ${m.text().slice(0, 200)}`)); page.on("pageerror", (e) => log.push(`${at()} pageerror ${String(e).slice(0, 300)}`));
  page.on("requestfailed", (r) => log.push(`${at()} request failed ${r.url().slice(-70)} ${r.failure()?.errorText}`)); page.on("response", (r) => r.status() >= 400 && log.push(`${at()} ${r.status()} ${r.url().slice(-70)}`));
  await signIn(page, "brian@mechanicpro.test"); const cookies = await page.context().cookies(), stored = await page.evaluate(() => Object.entries(localStorage)); let n = 0, bad = 0, closed = 0;
  while (Date.now() - t0 < secs * 1000) {
    n++; await page.context().addCookies(cookies); await page.evaluate((all) => all.forEach(([k, v]) => localStorage.setItem(k, v)), stored); await page.goto("/"); await page.reload(); await page.locator(".appShell").waitFor({ timeout: 8000 }).catch(async () => { closed++; if (closed <= 2) console.log("BLANK app did not open: " + JSON.stringify((await page.evaluate(() => document.body.innerText)).slice(0, 200)) + "\n   " + log.slice(-15).join("\n   ")); });
    if (n % 2) await page.waitForTimeout((n * 37) % 400);
    log = []; await forget(page); log.push(at() + " -- goto sign-in"); await page.goto("/#/signin");
    if (await page.getByLabel("Email").waitFor({ timeout: 8000 }).then(() => false, () => true)) {
      bad++; if (bad <= 4) console.log(`BLANK #${n} at ${at()}: url ${page.url()} text ${JSON.stringify((await page.evaluate(() => document.body.innerText)).slice(0, 300))} root ${JSON.stringify((await page.evaluate(() => document.getElementById("root")?.innerHTML ?? "")).slice(0, 300))}\n   ` + log.slice(-25).join("\n   "));
    }
  }
  console.log(`BLANK total: ${n} times, ${bad} without the Email box, ${closed} where the app didn't open`);
});
