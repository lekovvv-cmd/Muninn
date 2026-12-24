import {
  test,
  btn,
  response,
  log,
  tile,
  assert,
  root,
  delay,
  fs,
  detail,
  expect,
} from "./browser.mjs";
const key = process.env.WORKER_SECRET;
assert(
  key && (await (await fetch(root + "health")).json()).worker === "offline",
);
delete process.env.WORKER_SECRET;
const worker = async (op, body = {}) =>
  fetch(root + "worker/" + op, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + key,
    },
    body: JSON.stringify(body),
  });
await test(async (p) => {
  const create = async (text) => {
    await btn(p, "Добавить").click();
    await p.locator(".overlay textarea").fill(text);
    const saved = response(p);
    await btn(p.locator(".overlay"), "Сохранить").click();
    const c = await (await saved).json();
    await tile(p, c.id).waitFor();
    const job = await (await worker("claim")).json();
    assert.equal(job.trace, c.trace);
    return [c.id, job.lease_id];
  };
  for (const [name, body, label] of [
    ["invalid", { result: "{" }, "Некорректный ответ модели"],
    ["quota", { error: "quota" }, "Квота исчерпана"],
    ["unavailable", { error: "unavailable" }, "Нет связи с моделью"],
    ["delete", {}, null],
  ]) {
    const [id, lease_id] = await create("Синтетическая запись " + name);
    try {
      if (name === "delete") {
        await tile(p, id).click();
        await p.getByText("Удалить материал").click();
        await btn(p, "Удалить").click();
        await p.locator("aside").waitFor({ state: "detached" });
        assert.equal(
          (await worker("finish", { lease_id, error: "timeout" })).status,
          409,
        );
        assert.equal((await fetch(root + "items/" + id)).status, 404);
      } else {
        let lease = lease_id;
        for (let n = 0; n < 3; n++) {
          const done = await (
            await worker("finish", { lease_id: lease, ...body })
          ).json();
          if (done.state !== "queued") break;
          let job;
          let retries=0; do {
            await delay(1200);
            job = await (await worker("claim")).json();
          } while (!job&&++retries<35);assert(job);
          lease = job.lease_id;
        }
        await expect(tile(p, id)).toContainText(label, { timeout: 20000 });
        await tile(p, id).click();
        await expect(p.locator("aside")).toContainText(label);
        if (name === "quota") {
          assert.equal(await (await worker("claim")).json(), null);
          const req = p.waitForResponse(
            (r) => r.url().includes("/retry") && r.ok(),
          );
          await p.getByText("Повторить разбор").click();
          await req;
          assert.equal((await detail(id)).state, "queued");
        }
        if (name === "invalid")
          await p.screenshot({ path: "docs/night/error.png" });
        await p.keyboard.press("Escape");
      }
      log({ name, pass: true });
    } finally {
      await fetch(root + "items/" + id, { method: "DELETE" });
      await p.reload();
    }
  }
  const [lost] = await create(
    "Экскурсия по обсерватории. Как работает радиотелескоп.",
  );
  fs.writeFileSync(".runtime/lost", lost);
  log({ lost });
});
