import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

test("Обрыв после записи, повтор и дополнительный снимок ссылки", async ({
  page,
  request,
}) => {
  const url = "https://example.org/" + crypto.randomUUID();
  await page.goto("/");
  const field = page.getByPlaceholder("Вставь ссылку или текст");
  await field.fill(url);
  let id = "";
  await page.route(
    "**/spaces/personal/items?provider=auto&duplicate=false",
    async (route) => {
      const saved = await route.fetch();
      id = (await saved.json()).id;
      await route.abort("connectionreset");
    },
    { times: 1 },
  );
  try {
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("Нет связи");
    await expect(field).toHaveValue(url);
    expect(id).toBeTruthy();
    await page.getByRole("button", { name: "Повторить" }).click();
    await expect(page.locator(".grid .tile")).toHaveCount(1);
    await page.locator(".grid .tile").click();
    await expect(page.locator("aside")).toContainText("Ссылка сохранена");
    await page
      .locator("aside input[type=file]")
      .setInputFiles("../server/demo/beans.png");
    await expect(page.locator("aside img")).toHaveCount(1);
    const result = await (await request.get("/api/v1/items/" + id)).json();
    expect(result.source_url).toBe(url);
    expect(result.assets).toHaveLength(1);
  } finally {
    if (id) await request.delete("/api/v1/items/" + id);
  }
});

test("Перетаскивание PNG в демо, выбор дубликата, правка и повтор", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByLabel("Пространство").selectOption("demo");
  await expect(page.locator(".grid .tile")).toHaveCount(30);
  const bytes = readFileSync("../server/demo/salad.png").toString("base64");
  const dataTransfer = await page.evaluateHandle((data) => {
    const d = new DataTransfer();
    d.items.add(
      new File(
        [Uint8Array.from(atob(data), (c) => c.charCodeAt(0))],
        "example.png",
        { type: "image/png" },
      ),
    );
    return d;
  }, bytes);
  await page.locator("main").dispatchEvent("drop", { dataTransfer });
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByText("Открыть сохранённое")).toBeVisible();
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" && r.url().includes("duplicate=true"),
  );
  await page.getByText("Сохранить ещё раз").click();
  const id = (await (await response).json()).id;
  expect(id).toBeTruthy();
  try {
    await expect(page.locator(".grid .tile")).toHaveCount(31);
    await page.locator(".grid .tile").first().click();
    await expect(page.locator("aside")).toContainText("150 г");
    await page.getByText("Исправить").click();
    await page.getByLabel("Ингредиент", { exact: true }).first().fill("горох");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(page.locator("aside")).toContainText("горох");
    await page.getByText("Повторить · демо").click();
    await expect
      .poll(async () => {
        const r = await (await request.get("/api/v1/items/" + id)).json();
        return [r.input_revision, r.state, r.fields.ingredients[0].name];
      })
      .toEqual([2, "ready", "горох"]);
    await page.keyboard.press("Escape");
    await page.getByLabel("Поиск").fill("с горохом");
    await expect(page.locator(".grid .tile")).toHaveCount(1);
  } finally {
    await request.delete("/api/v1/items/" + id);
  }
});
