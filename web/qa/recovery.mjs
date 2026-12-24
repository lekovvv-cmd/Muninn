import {
  test,
  ready,
  tile,
  assert,
  root,
  fs,
  detail,
  expect,
} from "./browser.mjs";
const ids = JSON.parse(fs.readFileSync(".runtime/series"));
const first = fs.readFileSync(".runtime/first", "utf8");
const saved = await detail(first);
assert.deepEqual(
  saved.placements[0],
  JSON.parse(fs.readFileSync(".runtime/placement")),
);
assert.equal(saved.title, "Солнечный гарнир");
assert(saved.assets.length);
const lost = await ready(fs.readFileSync(".runtime/lost", "utf8"));
assert(lost.last_job.attempts >= 2);
for (const n of [20, 22, 21, 23, 25, 31, 8]) {
  const r = await fetch(root + "items/" + ids[n] + "/retry", {
    method: "POST",
  });
  assert(r.ok);
}
await test(async (p) => {
  await tile(p, first).click();
  await expect(p.locator("aside h2")).toHaveText(saved.title);
  await expect(p.locator("aside img")).toHaveCount(1);
  await p.keyboard.press("Escape");
  await p.getByLabel("Поиск").fill("с кукурузой без майонеза");
  await expect(p.locator(".grid .tile")).toHaveCount(1, { timeout: 20000 });
  await expect(tile(p, first)).toBeVisible();
  await expect(tile(p, first).locator("svg.lucide-pin")).toHaveCount(1);
});
for (const n of [20, 22, 21, 23, 25, 31, 8]) await ready(ids[n]);
const add = async () =>
  await (
    await fetch(root + "spaces/personal/items?duplicate=true", {
      method: "POST",
      headers: {
        "Idempotency-Key": crypto.randomUUID(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        text: "Ботанический сад. Оранжерея папоротников открыта весной.",
      }),
    })
  ).json();
const original = await add();
await ready(original.id);
const copy = await add();
try {
  const c = await ready(copy.id);
  assert(c.last_job.metrics.cache === 1);
  assert(c.last_job.metrics.calls === 0);
} finally {
  await fetch(root + "items/" + copy.id, { method: "DELETE" });
}
