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
} from "./browser.mjs";
await test(async (p) => {
  await p.locator(".grid .tile").first().waitFor();
  for (let n = 0; n < 3; n++) {
    await btn(p, "Добавить").click();
    const saving = response(p);
    const t = performance.now();
    await p
      .locator(".overlay input[type=file]")
      .setInputFiles("server/demo/salad.png");
    const c = await (await saving).json();
    const post = performance.now() - t;
    const node = tile(p, c.id);
    await node.locator("img").evaluate((i) => i.decode());
    const thumbnail = performance.now() - t;
    await node.click();
    await p.getByText(/Облачная модель через/).waitFor({ timeout: 180000 });
    log({
      id: c.id,
      trace: c.trace,
      request: c.request_ms,
      post,
      thumbnail,
      visible: performance.now() - t,
    });
    const result = await ready(c.id);
    assert.equal(result.last_job.metrics.cache, 0);
    await p.keyboard.press("Escape");
    await fetch(root + "items/" + c.id, { method: "DELETE" });
    await p.reload();
    await p.locator(".grid .tile").first().waitFor();
    await delay(400);
  }
});
