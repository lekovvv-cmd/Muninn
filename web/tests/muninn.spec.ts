import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
const query = "с кукурузой без майонеза";
const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (
      m.type() === "warning" &&
      m.text().includes("GL Driver Message") &&
      m.text().includes("GPU stall due to ReadPixels")
    )
      return;
    if (["error", "warning"].includes(m.type())) errors.push(m.text());
  });
  await page.goto("/");
  await expect(page).toHaveTitle(/Muninn/);
  await expect(page.locator("vite-error-overlay")).toHaveCount(0);
});
test.afterEach(() => expect(errors).toEqual([]));
async function shot(page: Page, name: string) {
  if (name === "gallery")
    await page
      .locator(".grid img")
      .evaluateAll((images) =>
        Promise.all(images.map((i) => (i as HTMLImageElement).decode())),
      );
  if (process.env.SHOTS)
    await page.screenshot({ path: process.env.SHOTS + "/" + name + ".png" });
}
async function demo(page: Page) {
  await page.getByLabel("Пространство").selectOption("demo");
  await expect(page.locator(".grid .tile")).toHaveCount(30);
  await page.evaluate(() => document.fonts.ready);
  await page
    .locator(".grid img")
    .first()
    .evaluate((img) => (img as HTMLImageElement).decode());
}
test("Галерея, подтверждение, камера, временная подборка", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await demo(page);
  await shot(page, "gallery");
  await page.getByRole("button", { name: "Карта", exact: true }).click();
  await page.locator(".overview").filter({ hasText: "Рецепты" }).click();
  await expect(page.locator(".node").first()).toBeVisible();
  await expect(page.locator(".world canvas")).toHaveCount(1);
  await page.keyboard.press("Control+k");
  const box = page.getByLabel("Поиск");
  await box.fill(query);
  await expect(page.locator(".hit")).toHaveCount(4);
  const world = page.locator(".world");
  const before = await world.getAttribute("data-camera");
  await shot(page, "map");
  await page.locator(".hit").filter({ hasText: "Салат без майонеза" }).click();
  await page.getByRole("button", { name: "Открыть", exact: true }).click();
  await expect(page.getByText("Почему найдено?")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(world).toHaveAttribute("data-camera", before!);
  await expect(box).toHaveValue(query);
  await page.getByRole("button", { name: "Собрать" }).click();
  await expect(page.locator(".grid .tile")).toHaveCount(4);
  await page.locator(".grid .tile").first().click();
  await page.getByText("150 г", { exact: true }).click();
  await expect(page.getByText("Сверьте с изображением")).toBeVisible();
  await page
    .locator("aside img")
    .evaluate((img) => (img as HTMLImageElement).decode());
  await shot(page, "proof");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(world).toBeVisible();
  await expect(world).toHaveAttribute("data-camera", before!);
  await expect(page.locator(".node.selected")).toHaveCount(1);
  const rect = (await world.boundingBox())!;
  // Chromium отправляет wheel с целыми экранными координатами.
  const pointer = {
    x: Math.round(rect.x + rect.width * 0.35) - rect.x,
    y: Math.round(rect.y + rect.height * 0.42) - rect.y,
  };
  await page.mouse.move(rect.x + pointer.x, rect.y + pointer.y);
  await page.mouse.wheel(0, -95);
  await expect(world).not.toHaveAttribute("data-camera", before!);
  const a = JSON.parse(before!),
    b = JSON.parse((await world.getAttribute("data-camera"))!);
  expect(b.z).toBeGreaterThan(a.z);
  for (const key of ["x", "y"] as const)
    expect((pointer[key] - a[key]) / a.z).toBeCloseTo(
      (pointer[key] - b[key]) / b.z,
      2,
    );
});
for (const [width, height] of [
  [360, 800],
  [390, 844],
]) {
  test("Телефон " + width, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await demo(page);
    await expect(page.locator("nav")).toBeVisible();
    await page.getByLabel("Поиск").fill(query);
    await expect(page.locator(".grid .tile")).toHaveCount(4);
    await shot(page, "phone-" + width);
    await page.locator(".grid .tile").first().click();
    await expect(page.locator("aside h2")).toHaveText("Салат без майонеза");
    await expect(page.getByText("Шаги")).toBeVisible();
    expect(
      await page
        .locator("aside")
        .evaluate((el) => el.scrollWidth - el.clientWidth),
    ).toBeLessThan(2);
    await shot(page, "recipe-" + width);
    await page.getByLabel("Закрыть").click();
    await expect(page.getByLabel("Поиск")).toHaveValue(query);
    await page.getByRole("button", { name: "Карта", exact: true }).click();
    await expect(page.locator(".overview").first()).toBeVisible();
  });
}
test("Личный снимок, правка, поиск и удаление", async ({
  page,
  context,
  request,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await expect(
    page.getByText("Сохрани первую ссылку, заметку или картинку"),
  ).toBeVisible();
  await shot(page, "empty");
  const image = readFileSync("../server/demo/salad.png").toString("base64");
  await page.evaluate(async (data) => {
    const blob = new Blob(
      [Uint8Array.from(atob(data), (c) => c.charCodeAt(0))],
      { type: "image/png" },
    );
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
  }, image);
  await page.keyboard.press("Control+v");
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" && r.url().includes("personal/items"),
  );
  await page
    .getByRole("button", { name: "Сохранить", exact: true })
    .last()
    .click();
  const id = (await (await response).json()).id;
  expect(id).toBeTruthy();
  try {
    await page.locator(".tile").first().click();
    await page.getByText("Исправить").click();
    await page.getByLabel("Название").fill("Тестовый салат");
    await page
      .getByRole("combobox", { name: "Тип", exact: true })
      .selectOption("recipe");
    await page
      .getByRole("combobox", { name: "Состав", exact: true })
      .selectOption("complete");
    await page.getByRole("button", { name: "Ингредиент", exact: true }).click();
    await page.getByLabel("Ингредиент", { exact: true }).fill("кукуруза");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(page.locator("aside h2")).toHaveText("Тестовый салат");
    await page.keyboard.press("Escape");
    await page.getByLabel("Поиск").fill(query);
    await expect(page.locator(".grid .tile")).toHaveCount(1);
    await page.getByRole("button", { name: "Карта", exact: true }).click();
    const card = page.locator(".node").first();
    const p = await card.boundingBox();
    if (!p) throw Error("Нет позиции");
    const x = p.x + p.width / 2,
      y = p.y + p.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 92, y + 24, { steps: 10 });
    await page.mouse.up();
    await expect(page.getByText("Позиция закреплена")).toBeVisible();
    await page.reload();
    await expect(page.locator(".node svg.lucide-pin")).toHaveCount(1);
    await page.locator(".node").click();
    await page.getByRole("button", { name: "Открыть", exact: true }).click();
    await page.getByText("Удалить материал").click();
    await page.getByRole("button", { name: "Удалить", exact: true }).click();
    await expect(page.locator("aside")).toHaveCount(0);
  } finally {
    await request.delete("/api/v1/items/" + id);
  }
});
