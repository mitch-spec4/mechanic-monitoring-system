import { test } from "@playwright/test";
import { openPage, signIn } from "./helpers";

test("open and close the route map", async ({ page }) => {
  test.setTimeout(480_000);
  const off = process.env.MAP === "off";
  await page.addInitScript((off) => {
    const w = window as any; w.__slow = []; w.__gl = 0;
    if (off) { const real = HTMLCanvasElement.prototype.getContext as any; (HTMLCanvasElement.prototype as any).getContext = function (kind: string, ...rest: any[]) { return /webgl/.test(kind) ? null : real.call(this, kind, ...rest); }; }
    const timed = (proto: any, name: string, label: string) => {
      const d = Object.getOwnPropertyDescriptor(proto, name); if (!d || typeof d.value !== "function" || !d.writable) return;
      proto[name] = function (...a: any[]) { const t = performance.now(); try { const r = d.value.apply(this, a); if (label === "gl.") w.__gl++; return r; } finally { const ms = performance.now() - t; if (ms > 250) w.__slow.push(label + name + " " + Math.round(ms) + "ms"); } };
    };
    for (const n of Object.getOwnPropertyNames(WebGL2RenderingContext.prototype)) if (n !== "constructor") timed(WebGL2RenderingContext.prototype, n, "gl.");
    timed(HTMLCanvasElement.prototype, "getContext", "canvas.");
    const ext = WebGL2RenderingContext.prototype.getExtension; WebGL2RenderingContext.prototype.getExtension = function (this: any, n: string) { const e: any = ext.call(this, n as any); if (e && n === "WEBGL_lose_context" && !e.__t) { e.__t = 1; const lose = e.loseContext.bind(e); e.loseContext = () => { const t = performance.now(); lose(); const ms = performance.now() - t; if (ms > 250) w.__slow.push("loseContext " + Math.round(ms) + "ms"); }; } return e; } as any;
  }, off);
  await signIn(page, "james@mechanicpro.test");
  await openPage(page, "Routes");
  const planner = page.locator(".routePlanner"), day = planner.getByLabel("Day");
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Nairobi" }).format(new Date());
  const people = await planner.getByLabel("Technician").locator("option").allTextContents();
  for (const label of people) { await planner.getByLabel("Technician").selectOption({ label }); await page.waitForTimeout(800); if (await planner.locator(".routeMarker").count()) break; }
  const waits = [0, 100, 250, 500, 800, 1200, 2000], end = Date.now() + 300_000; let n = 0, stalls = 0, worst = 0;
  while (Date.now() < end) {
    const wait = waits[n++ % waits.length];
    await day.fill("2020-01-06"); await planner.locator(".routeMarker").first().waitFor({ state: "detached", timeout: 90_000 });
    await day.fill(today); await planner.locator(".routeMarker").first().waitFor({ timeout: 90_000 }); await page.waitForTimeout(wait);
    const t = Date.now(); await day.fill("2020-01-06"); const filled = Date.now() - t;
    await planner.getByText(/Nothing to route/).waitFor({ timeout: 120_000 }); const [slow, gl] = await page.evaluate(() => { const w = window as any, s = [w.__slow, w.__gl]; w.__slow = []; w.__gl = 0; return s; });
    const ms = Date.now() - t; worst = Math.max(worst, ms);
    if (ms > 2000 || slow.length) { stalls++; console.log(`FREEZE #${n} closed ${wait}ms after the pins: ${ms}ms (typing the day ${filled}ms), gl calls ${gl}, slow: ${slow.join(", ").slice(0, 600)}`); }
  }
  console.log(`FREEZE total ${process.env.MAP}: ${n} opened and closed, ${stalls} slow, worst ${worst}ms`);
});
