import { useRef, useState } from "react";
import { api, fileBody, Failure, type Card } from "./data";
import type { Input } from "./Capture";

type Job = {
  key: string;
  input: Input;
  label: string;
  file?: File;
  state: "waiting" | "sending" | "saved" | "duplicate" | "error" | "removed";
  id?: string;
  error?: string;
  cancel?: boolean;
  copy?: boolean;
};
export function useImports(
  space: string,
  shown: (id: string, open: boolean) => void,
  refresh: () => void,
) {
  const queue = useRef<Job[]>([]),
    active = useRef(false);
  const [, render] = useState(0);
  function update() {
    render((v) => v + 1);
  }
  async function settle(job: Job) {
    const path = job.input.draft;
    if (
      path &&
      !queue.current.some(
        (j) =>
          j.input.draft === path && !["saved", "removed"].includes(j.state),
      )
    ) {
      await (await caches.open("muninn-inbox")).delete(path);
      if (location.search.includes("draft="))
        history.replaceState(null, "", "/");
    }
    window.setTimeout(
      () => {
        if (job.state === "saved" || job.state === "removed") dismiss(job);
      },
      job.state === "removed" ? 0 : 14000,
    );
  }
  function dismiss(job: Job) {
    queue.current = queue.current.filter((j) => j !== job);
    update();
  }
  async function process() {
    if (active.current) return;
    active.current = true;
    try {
      let job: Job | undefined;
      while ((job = queue.current.find((j) => j.state === "waiting"))) {
        job.state = "sending";
        update();
        const { input, file, key } = job;
        const text = input.text?.trim() || "";
        const link =
          text.match(/https?:\/\/(?:[\w.-]+\.)?tiktok\.com\/[^\s]+/i)?.[0] ||
          (input.draft ? text.match(/https?:\/\/\S+/i)?.[0] : undefined);
        try {
          if (!job.id) {
            const saved = await api<Card>(
              "/spaces/" +
                space +
                "/items?provider=" +
                (space === "demo" ? "fixture" : "auto") +
                "&duplicate=" +
                !!job.copy,
              {
                method: "POST",
                headers: {
                  "Idempotency-Key": key,
                  ...(input.device ? { "X-Muninn-Device": input.device } : {}),
                  ...(file ? {} : { "Content-Type": "application/json" }),
                },
                body: file
                  ? fileBody(file)
                  : JSON.stringify(
                      /^https?:\/\/\S+$/i.test(text)
                        ? { url: text }
                        : link
                          ? { url: link.replace(/[.,;)]+$/, "") }
                          : { text: input.text },
                    ),
              },
            );
            job.id = saved.id;
          }
          if (job.cancel) {
            const deletion = await fetch("/api/v1/items/" + job.id, {
              method: "DELETE",
            });
            if (!deletion.ok && deletion.status !== 404)
              throw new Error("Сервер не подтвердил удаление");
            job.state = "removed";
            refresh();
          } else {
            job.state = "saved";
            shown(job.id, false);
          }
          await settle(job);
        } catch (e) {
          if (e instanceof Failure && e.duplicate) {
            job.id = e.duplicate;
            job.state = job.cancel ? "removed" : "duplicate";
            if (job.cancel) await settle(job);
          } else {
            job.error = (e as Error).message;
            job.state = "error";
          }
        }
        update();
      }
    } finally {
      active.current = false;
    }
  }
  function enqueue(input: Input) {
    const batch = input.files?.length ? input.files : [undefined];
    batch.forEach((file, i) => {
      const key = input.draft ? input.draft + "-" + i : crypto.randomUUID();
      if (!queue.current.some((j) => j.key === key))
        queue.current.push({
          key,
          input,
          file,
          label: file?.name || input.text?.slice(0, 70) || "Текст",
          state: "waiting",
        });
    });
    update();
    void process();
  }
  function retry(j: Job, copy = false) {
    if (copy) {
      j.id = undefined;
      j.copy = true;
    }
    j.state = "waiting";
    update();
    void process();
  }
  function cancel(j: Job) {
    if (
      j.state === "duplicate" ||
      (j.state === "waiting" && !j.id) ||
      (j.state === "error" && !j.cancel)
    ) {
      j.state = "removed";
      void settle(j);
    } else {
      j.cancel = true;
      if (j.state !== "sending") retry(j);
    }
    update();
  }
  const list = queue.current.filter((j) => j.state !== "removed");
  const panel = list.length > 0 && (
    <section
      aria-label="Очередь добавления"
      className="importQueue"
      aria-live="polite"
    >
      {list.map((j) => (
        <div key={j.key}>
          <strong>{j.label}</strong>
          {j.state === "duplicate" ? (
            <>
              <span>Уже сохранено</span>
              <button
                onClick={() => {
                  cancel(j);
                  shown(j.id!, true);
                }}
              >
                Открыть сохранённое
              </button>
              <button onClick={() => retry(j, true)}>Сохранить ещё раз</button>
              <button onClick={() => cancel(j)}>Пропустить</button>
            </>
          ) : j.state === "error" ? (
            <>
              <span role="alert">
                {j.cancel ? "Не удалось отменить. " : ""}
                {j.error}
              </span>
              <button onClick={() => retry(j)}>Повторить</button>
              {!j.cancel && <button onClick={() => cancel(j)}>Закрыть</button>}
            </>
          ) : (
            <>
              <span>
                {j.cancel
                  ? "Отменяю…"
                  : j.state === "waiting"
                    ? "В очереди"
                    : j.state === "saved"
                      ? "Сохранено"
                      : "Сохраняю…"}
              </span>
              {!j.cancel && <button onClick={() => cancel(j)}>Отменить</button>}
              {j.state === "saved" && (
                <button aria-label="Скрыть" onClick={() => dismiss(j)}>
                  ×
                </button>
              )}
            </>
          )}
        </div>
      ))}
    </section>
  );
  return { enqueue, panel };
}
