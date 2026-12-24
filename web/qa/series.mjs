import {
  test,
  ready,
  btn,
  response,
  log,
  tile,
  assert,
  root,
  delay,
  fs,
  cases,
  detail,
  expect,
} from "./browser.mjs";
await test(async (p) => {
  const ids =
    process.argv[2] === "verify"
      ? JSON.parse(fs.readFileSync(".runtime/series"))
      : {};
  const submit = (r) => {
    if (
      r.request().method() === "POST" &&
      r.url().includes("spaces/personal/items") &&
      r.ok()
    )
      pending.push(r.json());
  };
  const pending = [];
  await p.locator(".grid .tile").first().waitFor();
  await p.setViewportSize({ width: 360, height: 800 });
  if (process.argv[2] !== "verify") {
    p.on("response", submit);
    await btn(p, "Добавить").click();
    const batch = [2, 20, 4, 6, 8, 22];
    await p
      .locator(".overlay input[type=file]")
      .setInputFiles(batch.map((n) => ".runtime/" + n + ".png"));
    await p.locator(".overlay").waitFor({ state: "detached", timeout: 90000 });
    assert.equal(pending.length, batch.length);
    for (const [j, item] of (await Promise.all(pending)).entries())
      ids[batch[j]] = item.id;
    p.off("response", submit);
    await tile(p, ids[22]).waitFor();
    await p.screenshot({ path: "docs/m15/batch.png" });
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= 360));
    for (const n of [21, 23, 25, 31]) {
      await btn(p, "Добавить").click();
      await p.locator(".overlay textarea").fill(cases[n].text);
      const saved = response(p);
      await btn(p.locator(".overlay"), "Сохранить").click();
      ids[n] = (await (await saved).json()).id;
      await p.locator(".overlay").waitFor({ state: "detached" });
    }
    fs.writeFileSync(".runtime/series", JSON.stringify(ids));
  }
  for (const [n, id] of Object.entries(ids)) {
    const c = await ready(id);
    assert.equal(c.fields.kind, cases[n].fields.kind);
  }
  const bean = await detail(ids[2]);
  assert(bean.fields.ingredients.some((x) => x.name.includes("фасоль")));
  assert(!bean.fields.ingredients.some((x) => x.name.includes("кукуруз")));
  const astro = await detail(ids[20]);
  assert(
    !["Недавние", "Дизайн", "DevOps", "Рецепты"].includes(
      astro.placements[0].title,
    ),
  );
  await p.reload();
  await tile(p, ids[31]).waitFor();
  await p.screenshot({ path: "docs/m15/phone.png" });
  await p.setViewportSize({ width: 1440, height: 900 });
  await delay(700);
  await p.screenshot({ path: "docs/m15/gallery.png" });
  const q = "Saturn telescope";
  const matches = await (
    await fetch(root + "spaces/personal/items?q=" + encodeURIComponent(q))
  ).json();
  log({ q, semantic: matches.items.map((c) => [c.title, c.reasons]) });
  assert(matches.items.some((c) => c.id === ids[20]));
  await p.getByLabel("Поиск").fill(q);
  await expect(tile(p, ids[20])).toBeVisible({ timeout: 20000 });
  await tile(p, ids[20]).click();
  await p.locator("aside").getByText("Близко по смыслу").waitFor();
  await p.screenshot({ path: "docs/m15/semantic.png" });
});
