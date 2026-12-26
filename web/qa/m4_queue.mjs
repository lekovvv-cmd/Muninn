import { chromium, expect } from "@playwright/test";
import assert from "node:assert/strict";
import fs from "node:fs";
const b = await chromium.launch();
const p = await b.newPage();
const base = "http://127.0.0.1:8185";
const saved = [];
try {
  await p.goto(base);
  await expect(p.locator(".cloud")).toBeVisible();
  const paste = async (target, text) =>
    target.evaluate((e, t) => {
      const d = new DataTransfer();
      d.setData("text/plain", t);
      return e.dispatchEvent(
        new ClipboardEvent("paste", {
          clipboardData: d,
          bubbles: true,
          cancelable: true,
        }),
      );
    }, text);
  assert(await paste(p.getByLabel("Поиск", { exact: true }), "Текст поиска"));
  assert(
    await paste(
      await p.locator("body").evaluateHandle((el) =>
        el.appendChild(
          Object.assign(document.createElement("div"), {
            contentEditable: "true",
          }),
        ),
      ),
      "Редактор",
    ),
  );
  let release;
  const gate = new Promise((r) => (release = r));
  let got;
  const ack = new Promise((r) => (got = r));
  await p.route(
    "**/spaces/personal/items?provider=auto*",
    async (r) => {
      const response = await r.fetch();
      const { id } = await response.json();
      if (id) saved.push(id);
      got(id);
      await gate;
      await r.fulfill({ response });
    },
    { times: 1 },
  );
  assert.equal(
    await paste(
      p.locator("main"),
      "Полевой журнал. Отмена синтетического теста.",
    ),
    false,
  );
  const id = await ack;
  assert(id);
  await p.getByText("Отменить", { exact: true }).click();
  release();
  await expect
    .poll(async () =>
      (await p.request.get(base + "/api/v1/items/" + id)).status(),
    )
    .toBe(404);
  await p
    .getByRole("button", { name: "Добавить", exact: true })
    .first()
    .click();
  await p.locator(".overlay input[type=file]").setInputFiles(
    [
      ".runtime/m4/test1.png",
      {
        name: "bad.png",
        mimeType: "image/png",
        buffer: Buffer.from("not PNG"),
      },
    ].map((x) =>
      typeof x === "string"
        ? {
            name: "good.png",
            mimeType: "image/png",
            buffer: fs.readFileSync(x),
          }
        : x,
    ),
  );
  await expect(p.locator(".importQueue [role=alert]")).toHaveCount(1);
  await expect(
    p.locator(".importQueue").getByText("Уже сохранено"),
  ).toBeVisible();
  await p.locator(".importQueue").getByText("Повторить").last().click();
  await expect(p.locator(".importQueue [role=alert]")).toHaveCount(1);
  await p.getByLabel("Пространство").selectOption("shared");
  await expect(p.locator(".presence")).toBeVisible();
  await paste(p.locator("main"), "Общая синтетика");
  await expect(
    p.locator(".overlay").getByText("Сохранить на общей доске"),
  ).toBeVisible();
  await p.keyboard.press("Escape");
  console.log(
    "paste, inputs, cancel after server write, independent retry, shared confirmation ok",
  );
} finally {
  for (const id of saved) await p.request.delete(base + "/api/v1/items/" + id);
  await b.close();
}
