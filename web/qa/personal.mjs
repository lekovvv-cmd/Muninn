import {
  test,
  ready,
  paste,
  fs,
  btn,
  assert,
  url,
  tile,
  expect,
  detail,
  delay,
} from "./browser.mjs";
fs.mkdirSync("docs/m15", { recursive: true });
await test(async (p, ctx) => {
  let id;
  if (process.argv[2] === "continue")
    id = fs.readFileSync(".runtime/first", "utf8");
  else {
    id = await paste(p, ".runtime/0.png");
    fs.writeFileSync(".runtime/first", id);
  }
  await p.close();
  const first = await ready(id);
  assert.equal(first.analysis.model, "gpt-6-luna");
  const q = await ctx.newPage();
  await q.goto(url);
  await q.getByLabel("Поиск").fill("с кукурузой без майонеза");
  await expect(tile(q, id)).toBeVisible({ timeout: 20000 });
  await tile(q, id).click();
  await expect(q.locator("aside")).toContainText("135 г", { timeout: 15000 });
  await q.screenshot({ path: "docs/m15/proof.png" });
  await q.getByText("Исправить").click();
  await q.getByLabel("Название").fill("Солнечный гарнир");
  await btn(q, "Сохранить").click();
  await expect(q.locator("aside h2")).toHaveText("Солнечный гарнир");
  const wait = q.waitForResponse((r) => r.url().includes("/retry") && r.ok());
  await q.getByText("Повторить разбор").click();
  await wait;
  assert.equal((await ready(id)).title, "Солнечный гарнир");
  await q.keyboard.press("Escape");
  await btn(q, "Карта").click();
  const node = q.locator('.node[data-card="' + id + '"]');
  await node.waitFor();
  await delay(500);
  const box = await node.boundingBox();
  const x = box.x + box.width / 2,
    y = box.y + box.height / 2;
  await q.mouse.move(x, y);
  await q.mouse.down();
  await q.mouse.move(x + 92, y + 24, { steps: 10 });
  await q.mouse.up();
  await q.getByText("Позиция закреплена").waitFor();
  const item = await detail(id);
  assert(item.placements[0].pinned);
  fs.writeFileSync(".runtime/placement", JSON.stringify(item.placements[0]));
  await q.screenshot({ path: "docs/m15/moved.png" });
});
