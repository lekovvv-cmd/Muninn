// Muninn share target v3. API responses and personal media are never cached.
const inbox = "muninn-inbox";
self.addEventListener("install", (e) => e.waitUntil(self.skipWaiting()));
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
function message(text, retry = false) {
  return new Response(
    '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Muninn</title><body style="font:18px system-ui;padding:8%;color:#214f45;background:#f5f5f1"><h2>Muninn</h2><p>' +
      text +
      '</p><a href="/">Открыть коллекцию</a>' +
      (retry
        ? '<script>addEventListener("online",()=>location.reload()); setTimeout(()=>location.reload(),15000)</script>'
        : "") +
      "</body></html>",
    {
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      },
    },
  );
}
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (u.origin !== self.location.origin) return;
  if (u.pathname === "/" && e.request.mode === "navigate") {
    e.respondWith(
      fetch(e.request).catch(() =>
        message(
          u.searchParams.has("draft")
            ? "Черновик сохранён на устройстве. После подключения откроется коллекция."
            : "Сервер недоступен. Повторим подключение автоматически.",
          true,
        ),
      ),
    );
    return;
  }
  if (u.pathname !== "/share" || e.request.method !== "POST") return;
  e.respondWith(
    (async () => {
      try {
        const form = await e.request.formData();
        const files = form.getAll("files");
        if (
          files.some(
            (f) =>
              f.size > (f.type.startsWith("video/") ? 64 : 15) * 1024 * 1024,
          )
        )
          return message(
            "Файл слишком большой. Ограничение для снимков 15 МиБ, для видео 64 МиБ.",
          );
        const id = crypto.randomUUID();
        const cache = await caches.open(inbox);
        const binding = await cache.match("/device");
        if (!binding)
          return message(
            "Сначала откройте личную коллекцию и подключите устройство.",
          );
        const target = await binding.json();
        if (!["phone", "owner"].includes(target.role))
          return message("Отправка доступна только в личную коллекцию.");
        const response = new Response(form);
        response.headers.set("X-Device", target.id);
        response.headers.set("X-Auto", target.automatic ? "1" : "0");
        response.headers.set("X-Expires", String(Date.now() + 7 * 86400000));
        await cache.put("/draft/" + id, response);
        return Response.redirect(u.origin + "/?draft=" + id, 303);
      } catch {
        return message(
          "Не удалось записать черновик. Проверьте свободное место и доступ к хранилищу браузера.",
        );
      }
    })(),
  );
});
