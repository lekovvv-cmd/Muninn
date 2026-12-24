import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
import assert from "node:assert/strict";
export { fs, expect, assert };
export const url = "http://127.0.0.1:8185";
export const root = url + "/api/v1/";
export const cases = JSON.parse(fs.readFileSync(".runtime/cases.json"));
export const delay = (ms) => new Promise((r) => setTimeout(r, ms));
export const response = (p) =>
  p.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().includes("spaces/personal/items") &&
      r.ok(),
    { timeout: 30000 },
  );
export const tile = (p, id) => p.locator('.grid [data-card="' + id + '"]');
export const btn = (p, name) => p.getByRole("button", { name, exact: true });
export const detail = async (id) =>
  await (await fetch(root + "items/" + id)).json();
export const log = (data) => {
  fs.appendFileSync(".runtime/measure.jsonl", JSON.stringify(data) + "\n");
  console.log(JSON.stringify(data));
};
export const ready = async (id) => {
  for (let i = 0; i < 320; i++) {
    const c = await detail(id);
    if (!["queued", "running"].includes(c.state)) {
      log({
        id,
        state: c.state,
        job: c.last_job,
        title: c.title,
        group: c.placements?.[0]?.title,
        ingredients: c.fields?.ingredients,
        composition: c.fields?.composition,
      });
      assert.equal(c.state, "ready");
      return c;
    }
    await delay(500);
  }
  throw Error("timeout");
};
export async function test(run) {
  const b = await chromium.launch({ args: ["--enable-unsafe-swiftshader"] });
  try {
    const ctx = await b.newContext({
      viewport: { width: 1440, height: 900 },
      permissions: ["clipboard-read", "clipboard-write"],
      reducedMotion: "reduce",
    });
    ctx.setDefaultTimeout(25000);
    const p = await ctx.newPage();
    await p.goto(url);
    await p.getByLabel("Поиск").waitFor();
    await run(p, ctx);
  } finally {
    await b.close();
  }
}
export async function paste(p, path) {
  await p.evaluate(
    async (base64) => {
      const blob = new Blob(
        [Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))],
        { type: "image/png" },
      );
      await navigator.clipboard.write([
        new ClipboardItem({ "image/png": blob }),
      ]);
    },
    fs.readFileSync(path, "base64"),
  );
  await p.keyboard.press("Control+v");
  const saving = response(p);
  const start = performance.now();
  await btn(p.locator(".overlay"), "Сохранить").click();
  const c = await (await saving).json();
  const post = performance.now() - start;
  await tile(p, c.id)
    .locator("img")
    .evaluate((i) => i.decode());
  log({
    id: c.id,
    trace: c.trace,
    request: c.request_ms,
    post,
    thumbnail: performance.now() - start,
  });
  return c.id;
}
