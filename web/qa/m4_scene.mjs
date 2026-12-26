import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
import assert from "node:assert/strict";
const [phase, amount] = process.argv.slice(2),
  n = Number(amount);
const b = await chromium.launch({ args: ["--enable-unsafe-swiftshader"] });
const p = await b.newPage({
  viewport: { width: 1280, height: 720 },
  reducedMotion: "reduce",
});
const prefix = "docs/m4/" + phase + "-" + n;
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (e) => {
  if (e.type() === "error") errors.push(e.text().slice(0, 100));
});
p.setDefaultTimeout(11000);
try {
  const start = performance.now();
  await p.goto("http://127.0.0.1:8185/");
  assert.match(await p.title(), /Muninn/i);
  await expect(p.locator(".grid .tile")).toHaveCount(Math.min(n, 100));
  const gallery = performance.now() - start;
  await p.waitForTimeout(650);
  await p.screenshot({ path: prefix + "-gallery.png" });
  await p.getByRole("button", { name: "Карта", exact: true }).click();
  const world = p.locator("[data-camera]");
  await world.waitFor();
  await p.waitForTimeout(850);
  await p.screenshot({ path: prefix + "-map.png" });
  const widths = await p
    .locator(".node")
    .evaluateAll((nodes) =>
      nodes.map((el) => el.getBoundingClientRect().width),
    );
  const camera = await world.getAttribute("data-camera");
  if (n === 3 && phase === "after") {
    assert.equal(widths.length, 3);
    assert(Math.min(...widths) >= 180);
  }
  if (n > 3 && (await p.locator(".overview").count())) {
    await p.locator(".overview").first().click();
    await p.waitForTimeout(450);
  }
  const frames = await world.evaluate(
    (el) =>
      new Promise((resolve) => {
        const values = [];
        let last;
        function step(t) {
          if (last) values.push(t - last);
          last = t;
          el.dispatchEvent(
            new WheelEvent("wheel", {
              bubbles: true,
              deltaY: -5,
              clientX: 560,
              clientY: 368,
            }),
          );
          if (values.length === 60) resolve(values);
          else requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
      }),
  );
  const fps = 60000 / frames.reduce((x, y) => x + y);
  fs.writeFileSync(
    prefix + ".json",
    JSON.stringify({ gallery, camera, widths, fps, frames, errors }, null, 2),
  );
  console.log(phase, n, gallery, camera, widths[0], fps, errors);
  assert(!errors.length);
} finally {
  await b.close();
}
