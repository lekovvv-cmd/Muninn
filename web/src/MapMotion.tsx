import { useEffect, useRef, useState } from "react";
import { api, json } from "./data";
import { Settings2, LayoutDashboard, X } from "lucide-react";

type Camera = { x: number; y: number; z: number };
export function useMotion(key: string) {
  const [cam, render] = useState<Camera>(
    () =>
      JSON.parse(localStorage.getItem(key) || "null") || { x: 0, y: 0, z: 0 },
  );
  const state = useRef(cam),
    frame = useRef(0),
    animation = useRef(0);
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const stop = () => {
    cancelAnimationFrame(animation.current);
    animation.current = 0;
  };
  function change(next: Camera | ((c: Camera) => Camera)) {
    stop();
    state.current = typeof next === "function" ? next(state.current) : next;
    if (!frame.current)
      frame.current = requestAnimationFrame(() => {
        frame.current = 0;
        render(state.current);
      });
  }
  function focus(next: Camera) {
    stop();
    const start = performance.now(),
      from = state.current;
    if (!from.z || reduced()) return change(next);
    cancelAnimationFrame(frame.current);
    frame.current = 0;
    function step(t: number) {
      const u = Math.min(1, Math.max(0, (t - start) / 210)),
        k = 1 - (1 - u) ** 3;
      state.current =
        u === 1
          ? next
          : {
              x: from.x + (next.x - from.x) * k,
              y: from.y + (next.y - from.y) * k,
              z: from.z + (next.z - from.z) * k,
            };
      render(state.current);
      if (u < 1) animation.current = requestAnimationFrame(step);
    }
    animation.current = requestAnimationFrame(step);
  }
  function coast(vx: number, vy: number) {
    if (reduced() || Math.hypot(vx, vy) < 0.32) return;
    stop();
    let last = performance.now();
    const start = last;
    const step = (t: number) => {
      const dt = Math.max(0, Math.min(t - last, 34)),
        k = Math.exp(-(t - start) / 78);
      last = t;
      const c = state.current;
      state.current = { ...c, x: c.x + vx * dt * k, y: c.y + vy * dt * k };
      render(state.current);
      if (t - start < 310) animation.current = requestAnimationFrame(step);
    };
    animation.current = requestAnimationFrame(step);
  }
  useEffect(() => {
    let timer = 0;
    const save = () => {
      if (state.current.z)
        localStorage.setItem(key, JSON.stringify(state.current));
    };
    const defer = () => {
      clearTimeout(timer);
      timer = window.setTimeout(save, 160);
    };
    persist.current = defer;
    window.addEventListener("pagehide", save);
    return () => {
      stop();
      cancelAnimationFrame(frame.current);
      frame.current = 0;
      clearTimeout(timer);
      save();
      window.removeEventListener("pagehide", save);
    };
  }, [key]);
  const persist = useRef<() => void>(() => {});
  useEffect(() => {
    persist.current();
  }, [cam]);
  return { cam, change, focus, stop, coast };
}

type Plan = {
  moves: number;
  token: string;
  undo: boolean;
  fixed: number;
  rects: [number, number, number, number, string][];
};
export function MapOptions({
  space,
  readOnly,
  wheel,
  updated,
  report,
}: {
  space: string;
  readOnly: boolean;
  wheel: React.MutableRefObject<string>;
  updated: () => void;
  report: (s: string) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [plan, show] = useState<Plan>();
  const [busy, wait] = useState(false);
  const path = "/spaces/" + space + "/compact";
  async function preview() {
    wait(true);
    try {
      show(await api<Plan>(path));
    } catch (e) {
      report((e as Error).message);
      ref.current?.close();
    } finally {
      wait(false);
    }
  }
  async function apply(undo: boolean) {
    wait(true);
    try {
      await api(path + "?undo=" + undo, json("POST", { token: plan!.token }));
      updated();
      report(
        undo
          ? "Возвращены прежние позиции"
          : "Карта уложена. Отмена доступна в настройках карты",
      );
    } catch (e) {
      report((e as Error).message);
    } finally {
      ref.current?.close();
      wait(false);
    }
  }
  const rects = plan?.rects || [];
  const x = Math.min(...rects.map((r) => r[0])),
    y = Math.min(...rects.map((r) => r[1]));
  return (
    <>
      <button
        title="Настройки карты"
        aria-label="Настройки карты"
        onClick={() => {
          show(undefined);
          ref.current?.showModal();
        }}
      >
        <Settings2 />
      </button>
      <dialog
        ref={ref}
        className="mapDialog"
        onKeyDown={(e) => e.stopPropagation()}
      >
        <div className="row">
          <h2>{plan ? "Предпросмотр" : "Настройки карты"}</h2>
          <button aria-label="Закрыть" onClick={() => ref.current?.close()}>
            <X />
          </button>
        </div>
        {!plan ? (
          <>
            <label>
              Колесо и трекпад
              <select
                defaultValue={wheel.current}
                onChange={(e) => {
                  wheel.current = e.target.value;
                  localStorage.setItem("muninn.wheel", wheel.current);
                }}
              >
                <option value="auto">Автоматически</option>
                <option value="zoom">Масштаб</option>
                <option value="pan">Перемещение</option>
              </select>
            </label>
            <p className="muted">
              Щипок или Ctrl + колесо меняют масштаб. Пробел и перетаскивание
              двигают карту.
            </p>
            {!readOnly && (
              <button className="plain" disabled={busy} onClick={preview}>
                <LayoutDashboard />
                Уложить компактно
              </button>
            )}
          </>
        ) : (
          <>
            {!!rects.length && (
              <svg
                className="layoutPreview"
                viewBox={[
                  x - 16,
                  y - 16,
                  Math.max(...rects.map((r) => r[2])) - x + 32,
                  Math.max(...rects.map((r) => r[3])) - y + 32,
                ].join(" ")}
              >
                {rects.map(([l, t, r, b, name], i) => (
                  <g key={i}>
                    <rect
                      x={l}
                      y={t}
                      width={r - l}
                      height={b - t}
                      rx={18}
                      fill={["#a6d4bb", "#eacb99", "#b3cede", "#d9c6eb"][i % 4]}
                    />
                    <text
                      x={l + 14}
                      y={t + 48}
                      fontSize={Math.min(
                        32,
                        ((r - l - 24) / Math.max(1, name.length)) * 1.5,
                      )}
                    >
                      {name}
                    </text>
                  </g>
                ))}
              </svg>
            )}
            <p>
              Переместится {plan.moves} · Останутся закреплены {plan.fixed}
            </p>
            <div className="row wrap">
              <button
                className="plain"
                disabled={busy}
                onClick={() => ref.current?.close()}
              >
                Отмена
              </button>
              {plan.undo && (
                <button disabled={busy} onClick={() => apply(true)}>
                  Вернуть позиции
                </button>
              )}
              <button
                disabled={busy || !plan.moves}
                className="primary"
                onClick={() => apply(false)}
              >
                Применить
              </button>
            </div>
          </>
        )}
      </dialog>
    </>
  );
}
