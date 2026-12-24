import {
  test,
  fs,
  detail,
  assert,
  expect,
  tile,
  btn,
  delay,
  log,
  root,
} from "./browser.mjs";
const id = fs.readFileSync(".runtime/first", "utf8");
const first = await detail(id);
assert.deepEqual(
  first.placements[0],
  JSON.parse(fs.readFileSync(".runtime/placement")),
);
assert.equal(first.title, "Солнечный гарнир");
await test(async (p) => {
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  for (const width of [1440, 360]) {
    await p.setViewportSize({ width, height: width === 1440 ? 900 : 800 });
    await p.getByLabel("Поиск").fill("с кукурузой без майонеза");
    await expect(p.locator(".grid .tile")).toHaveCount(1, { timeout: 16000 });
    await tile(p, id).click();
    await expect(p.locator("aside h2")).toHaveText(first.title);
    await expect(p.locator("aside")).toContainText("135 г");
    await p.locator("aside img").evaluate((img) => img.decode());
    await p.screenshot({ path: "docs/m15/result-" + width + ".png" });
    assert(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    await p.keyboard.press("Escape");
    await p.getByLabel("Поиск").fill("");
    await p.locator("aside").waitFor({ state: "detached" });
    if (width === 1440) {
      await btn(p, "Карта").click();
      await p.locator(".world canvas").waitFor();
      await delay(700);
      await p.screenshot({ path: "docs/m15/map.png" });
      await btn(p, "Галерея").click();
    }
  }
  assert.deepEqual(errors, []);
  const flour = await (
    await fetch(
      root +
        "spaces/personal/items?limit=1&q=" +
        encodeURIComponent("с кукурузной мукой"),
    )
  ).json();
  assert.equal(flour.total, 1);
  assert.equal(
    flour.items[0].id,
    JSON.parse(fs.readFileSync(".runtime/series"))[4],
  );
  log({ widths: [360, 1440], resume: true, strict: true });
});
