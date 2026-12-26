import { chromium, expect } from "@playwright/test";
import assert from "node:assert/strict";
import fs from "node:fs";
const b = await chromium.launch({ args: ["--enable-unsafe-swiftshader"] });
const out = "docs/m4/";
const url = "http://127.0.0.1:8185/";
const problems = [];
try {
  for (const width of [1280, 360, 390, 1440]) {
    const phone = width < 700;
    const ctx = await b.newContext({
      viewport: { width, height: phone ? 800 : 720 },
      hasTouch: phone,
      isMobile: phone,
      reducedMotion: width === 1280 ? "no-preference" : "reduce",
      ...(width === 1280
        ? {
            recordVideo: {
              dir: ".runtime/video",
              size: { width, height: 720 },
            },
          }
        : {}),
    });
    const p = await ctx.newPage();
    const video = p.video();
    p.on("pageerror", (err) => problems.push(err.message));
    p.setDefaultTimeout(10000);
    await p.goto(url);
    await expect(p.locator(".grid .tile")).toHaveCount(3);
    await p.waitForTimeout(500);
    await p.screenshot({ path: out + width + ".png" });
    const search = p.getByLabel("Поиск", { exact: true });
    if (phone) {
      const a = await search.boundingBox(),
        f = await p.getByLabel("Фильтр по группе").boundingBox();
      assert(Math.abs(a.y - f.y) < 13);
      assert(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    const clip = p.locator(".grid .tile").filter({ hasText: "Салат" });
    await clip.click();
    const movie = p.locator("aside video");
    await expect(movie).toHaveAttribute("poster", /assets/);
    const strip = p.locator(".filmstrip");
    await strip.scrollIntoViewIfNeeded();
    await p.screenshot({ path: out + "frames-" + width + ".png" });
    if (width === 1280) {
      const previous = await movie.getAttribute("poster");
      await strip.locator("button[aria-pressed=false]").first().click();
      await expect(movie).not.toHaveAttribute("poster", previous);
      fs.writeFileSync(
        ".runtime/m4_selected",
        await movie.getAttribute("poster"),
      );
    }
    await p.keyboard.press("Escape");
    await expect(p.locator("aside")).toHaveCount(0);
    let poster = fs.readFileSync(".runtime/m4_selected", "utf-8");
    await expect(clip.locator("img")).toHaveAttribute(
      "src",
      new RegExp(poster),
    );
    if (width === 1440)
      await p.route("**/api/v1/assets/**", async (r) => {
        await new Promise((ok) => setTimeout(ok, 330));
        await r.continue();
      });
    await p.getByRole("button", { name: "Карта", exact: true }).click();
    const world = p.locator(".world");
    const camera = () => world.getAttribute("data-camera");
    await expect(p.locator(".node")).toHaveCount(3);
    if (width === 1440) {
      await world.evaluate((el) => {
        for (let i = 0; i < 20; i++)
          el.dispatchEvent(
            new WheelEvent("wheel", {
              ctrlKey: true,
              deltaY: i % 2 ? 14 : -14,
              bubbles: true,
              clientX: 500,
              clientY: 440,
            }),
          );
      });
      await expect.poll(() => p.locator(".node .art.loaded").count()).toBe(2);
      await p.unroute("**/api/v1/assets/**");
    }
    await expect(p.locator('.node img[src*="' + poster + '"]')).toHaveCount(1);
    await p.waitForTimeout(300);
    await p.screenshot({ path: out + "map-" + width + ".png" });
    const tile = p.locator(".node").last();
    if (phone) {
      await tile.tap();
      await expect(p.locator("aside")).toBeVisible();
      await p.keyboard.press("Escape");
      const rect = await tile.boundingBox();
      const touch = await ctx.newCDPSession(p);
      const event = (type, dx) =>
        touch.send("Input.dispatchTouchEvent", {
          type,
          touchPoints:
            type === "touchEnd"
              ? []
              : [{ x: rect.x + 20 + dx, y: rect.y + 18 }],
        });
      await event("touchStart", 0);
      await p.waitForTimeout(560);
      await event("touchMove", 22);
      await event("touchEnd", 22);
      await p.waitForTimeout(250);
      await expect(p.locator("aside")).toHaveCount(0);
    } else {
      await tile.click();
      await p
        .getByRole("button", { name: "Открыть", exact: true })
        .first()
        .click();
      await expect(p.locator("aside")).toBeVisible();
      await p.keyboard.press("Escape");
      await p.waitForTimeout(270);
      await p.mouse.move(700, 470);
      await world.focus();
      const original = await camera();
      await p.keyboard.press("ArrowRight");
      await expect.poll(camera).not.toEqual(original);
      let before = await camera();
      await p.mouse.wheel(60, 0);
      await expect.poll(camera).not.toEqual(before);
      before = await camera();
      await p.keyboard.down("Control");
      await p.mouse.wheel(0, -100);
      await p.keyboard.up("Control");
      await expect.poll(camera).not.toEqual(before);
      await p.waitForTimeout(250);
      const saved = await camera();
      const bounds = await world.boundingBox();
      const a = JSON.parse(before),
        b = JSON.parse(saved);
      assert(b.z > a.z);
      assert(
        Math.abs((700 - bounds.x - a.x) / a.z - (700 - bounds.x - b.x) / b.z) <
          1,
      );
      assert(
        Math.abs((470 - bounds.y - a.y) / a.z - (470 - bounds.y - b.y) / b.z) <
          1,
      );
      await p.reload();
      await expect.poll(camera).toEqual(saved);
      await search.fill("зеленью");
      await p.getByText("Собрать", { exact: true }).click();
      await p.getByText("Вернуться", { exact: true }).click();
      await search.clear();
      await p.getByLabel("Настройки карты", { exact: true }).click();
      await p.getByText("Уложить компактно").click();
      await expect(p.locator(".layoutPreview")).toBeVisible();
      await p.screenshot({ path: out + "preview.png" });
      await p.getByText("Отмена", { exact: true }).click();
      await p.getByRole("button", { name: "Галерея" }).click();
      await p.route("**/api/v1/assets/**", (r) => r.abort());
      await p.reload();
      await expect(
        p.locator(".grid").getByText("Ошибка обложки").first(),
      ).toBeVisible();
    }
    await ctx.close();
    if (video) await video.saveAs(out + "walkthrough.webm");
    console.log(width, "ok");
  }
  assert.deepEqual(problems, []);
} finally {
  await b.close();
}
