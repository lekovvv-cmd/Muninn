import "pixi.js/unsafe-eval";
import { useMotion, MapOptions } from "./MapMotion";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useMemo,
  memo,
  type PointerEvent,
} from "react";
import { ArrowLeft, Scan, Plus, Minus, LocateFixed, Pin } from "lucide-react";
import { api, json, load, type Group, type Card } from "./data";
import { Tile, Preview } from "./Card";

const NodeContent = memo(Tile);

type Camera = { x: number; y: number; z: number };
type Point = { x: number; y: number };
type Peer = Point & {
  peer: string;
  name: string;
  dragging: boolean;
  seen: number;
};
type Props = {
  groupData: Group[];
  query: string;
  chosenGroup: string;
  matches?: Record<string, number>;
  board: React.RefObject<WebSocket | null>;
  online: boolean;
  readOnly: boolean;
  items: Card[];
  hits: Card[];
  filtering: boolean;
  selected: string;
  choose: (id: string) => void;
  open: (id: string) => void;
  space: string;
  refresh: () => void;
  report: (s: string) => void;
  focus: number;
  active: boolean;
  reading: boolean;
};
const W = 256,
  H = 260;
const clamp = (z: number) => Math.min(2.4, Math.max(0.05, z));
function bounds(items: Point[]) {
  const x = Math.min(...items.map((c) => c.x)),
    y = Math.min(...items.map((c) => c.y));
  return {
    x,
    y,
    w: Math.max(...items.map((c) => c.x)) + W - x,
    h: Math.max(...items.map((c) => c.y)) + H - y,
  };
}
type Area = ReturnType<typeof bounds> & {
  id: string;
  title: string;
  total: number;
  list: Card[];
  count: number;
};
type Line = { from: Point; to: Point; manual: boolean; reason: string };
function Surfaces({
  areas,
  cam,
  links,
}: {
  areas: Area[];
  cam: Camera;
  links: Line[];
}) {
  const host = useRef<HTMLDivElement>(null);
  const [light, setLight] = useState(
    () =>
      !window.WebGL2RenderingContext ||
      navigator.hardwareConcurrency <= 8 ||
      (navigator as Navigator & { deviceMemory?: number }).deviceMemory! <= 4,
  );
  const plane = useRef<HTMLCanvasElement>(null);
  const hasLines = useRef(false);
  useLayoutEffect(() => {
    const canvas = plane.current;
    if (!canvas || (!hasLines.current && !links.length)) return;
    hasLines.current = links.length > 0;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    ctx.clearRect(0, 0, w, h);
    const { x, y, z } = cam;
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#205747";
    for (const l of links) {
      ctx.setLineDash(l.manual ? [] : [7, 5]);
      ctx.beginPath();
      ctx.moveTo(l.from.x * z + x, l.from.y * z + y);
      ctx.lineTo(l.to.x * z + x, l.to.y * z + y);
      ctx.stroke();
    }
  }, [light, areas, cam, links]);
  const [gfx, setGfx] = useState<import("pixi.js").Graphics>();
  useEffect(() => {
    let dispose = () => {},
      live = true;
    const el = host.current!;
    if (light) return;
    void import("pixi.js")
      .then(async ({ Application, Graphics }) => {
        if (!live) return;
        const app = new Application();
        await app.init({
          resizeTo: el,
          preference: "webgl",
          backgroundAlpha: 0,
          antialias: true,
          autoStart: false,
        });
        if (!live) {
          app.destroy(true);
          return;
        }
        const scene = new Graphics();
        el.appendChild(app.canvas);
        app.stage.addChild(scene);
        (el as HTMLDivElement & { render?: () => void }).render = () =>
          app.render();
        setGfx(scene);
        const observer = new ResizeObserver(() => {
          app.resize();
          app.render();
        });
        observer.observe(el);
        dispose = () => {
          observer.disconnect();
          app.destroy(true, { children: true });
        };
      })
      .catch(() => {
        if (live) setLight(true);
      });
    return () => {
      live = false;
      dispose();
    };
  }, []);
  useLayoutEffect(() => {
    if (!gfx || gfx.destroyed) return;
    gfx.clear();
    const { x, y, z } = cam;
    for (const a of areas) {
      gfx
        .roundRect(
          a.x * z + x - 12,
          a.y * z + y - 12,
          a.w * z + 24,
          a.h * z + 24,
          18,
        )
        .fill({ color: 0x205747, alpha: 0.052 })
        .stroke({ width: 1, color: 0x205747, alpha: 0.12 });
    }
    for (const l of links) {
      const x1 = l.from.x * z + x,
        y1 = l.from.y * z + y,
        x2 = l.to.x * z + x,
        y2 = l.to.y * z + y;
      const n = l.manual
        ? 1
        : Math.max(1, Math.floor(Math.hypot(x1 - x2, y1 - y2) / 12));
      for (let i = 0; i < n; i++) {
        const a = i / n,
          b = (i + (l.manual ? 1 : 0.55)) / n;
        gfx
          .moveTo(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a)
          .lineTo(x1 + (x2 - x1) * b, y1 + (y2 - y1) * b);
      }
      gfx.stroke({ color: 0x205747, width: 2 });
    }
    // Единственная перерисовка при изменении сцены.
    const draw = host.current as HTMLDivElement & { render?: () => void };
    draw?.render?.();
  }, [gfx, areas, cam, links]);
  return (
    <div ref={host} className="surfaces" aria-hidden>
      {light &&
        areas.map((a) => (
          <div
            key={a.id}
            className="areaTint"
            style={{
              width: a.w * cam.z + 24,
              height: a.h * cam.z + 24,
              transform:
                "translate(" +
                (a.x * cam.z + cam.x - 12) +
                "px," +
                (a.y * cam.z + cam.y - 12) +
                "px)",
            }}
          />
        ))}
      {light && (
        <canvas
          ref={plane}
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
          }}
        />
      )}
    </div>
  );
}

export default function World({
  board,
  online,
  readOnly,
  items: initial,
  hits: initialHits,
  groupData,
  query,
  chosenGroup,
  matches,
  filtering,
  selected,
  choose,
  open,
  space,
  refresh,
  report,
  focus,
  active,
  reading,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const key = "muninn.camera.v1." + space;
  const { cam, change: setCam, focus: fly, stop, coast } = useMotion(key);
  const wheelMode = useRef(localStorage.getItem("muninn.wheel") || "auto");
  const velocity = useRef({ x: 0, y: 0, t: 0 });
  const refit = useRef(false);
  const dragPosition = useRef<Card | undefined>(undefined);
  const dragFrame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(dragFrame.current), []);
  const history = useRef<Camera[]>([]),
    pointers = useRef(new Map<number, Point>()),
    spaceHeld = useRef(false),
    suppress = useRef(false);
  const [more, setMore] = useState(false);
  const drag = useRef<
    | {
        start: Point;
        last: Point;
        item?: Card;
        ready: boolean;
        moved: boolean;
        timer?: number;
      }
    | undefined
  >(undefined);
  const [moving, setMoving] = useState<Card>();
  const [peers, setPeers] = useState<Peer[]>([]);
  const [follow, setFollow] = useState("");
  const lastSent = useRef(0);
  useEffect(() => {
    const ws = board.current;
    if (!online || !ws) {
      setPeers([]);
      return;
    }
    function handle(e: MessageEvent) {
      const msg = JSON.parse(e.data);
      if (msg.left) setPeers((list) => list.filter((p) => p.peer !== msg.left));
      if (msg.peer)
        setPeers((list) => [
          ...list.filter((p) => p.peer !== msg.peer),
          { ...msg, seen: performance.now() },
        ]);
    }
    const timer = setInterval(
      () =>
        setPeers((list) =>
          list.filter((p) => performance.now() - p.seen < 10000),
        ),
      2500,
    );
    ws.addEventListener("message", handle);
    return () => {
      clearInterval(timer);
      ws.removeEventListener("message", handle);
    };
  }, [online, board]);
  useEffect(() => {
    const peer = peers.find((v) => v.peer === follow);
    if (peer)
      setCam((c) => ({
        ...c,
        x: size.w / 2 - peer.x * c.z,
        y: size.h / 2 - peer.y * c.z,
      }));
    else if (follow) setFollow("");
  }, [peers, follow]);
  const [level, setLevel] = useState(0);

  const [windowData, setWindowData] = useState<{
    items: Card[];
    hits: Card[];
  }>();
  const [crumb, setCrumb] = useState("");
  const large =
    groupData.reduce((sum, g) => sum + (g.main_count || 0), 0) > 100;
  const overview = cam.z * W < 86;
  const items = large && windowData ? windowData.items : initial;
  const hits = large && windowData && filtering ? windowData.hits : initialHits;
  const extent = useMemo(
    () =>
      groupData
        .filter((g) => g.main_count)
        .flatMap((g) => [
          { x: g.x0, y: g.y0 },
          { x: g.x1, y: g.y1 },
        ]),
    [groupData],
  );
  const all = large ? extent : items;
  useEffect(() => {
    if (!large || !active || !cam.z || overview) return;
    const ctl = new AbortController();
    const { x, y, z } = cam,
      { w, h } = size;
    const box = [
      (-x - w * 0.18) / z,
      (-y - h * 0.18) / z,
      (w * 1.18 - x) / z,
      (h * 1.18 - y) / z,
    ].join(",");
    const timer = setTimeout(async () => {
      try {
        const window = await load(space, "", 280, ctl.signal, "", false, box);
        const marked = filtering
          ? await load(space, query, 280, ctl.signal, chosenGroup, !!query, box)
          : window;
        if (!ctl.signal.aborted)
          setWindowData({ items: window.items, hits: marked.items });
      } catch (e) {
        if (!ctl.signal.aborted) report((e as Error).message);
      }
    }, 80);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [
    cam,
    size,
    overview,
    active,
    large,
    space,
    initial,
    query,
    chosenGroup,
    filtering,
  ]);
  const hitIds = useMemo(() => new Set(hits.map((c) => c.id)), [hits]);
  const areas = useMemo(() => {
    const map = new Map<string, Card[]>();
    for (const card of items) {
      const c = moving?.id === card.id ? moving : card;
      if (!map.has(c.group_id)) map.set(c.group_id, []);
      map.get(c.group_id)!.push(c);
    }
    if (large)
      return groupData
        .filter((g) => !!g.main_count)
        .map((g) => {
          const list = map.get(g.id) || [];
          return {
            id: g.id,
            title: g.title,
            list,
            total: g.main_count || 0,
            count:
              matches?.[g.id] ??
              initialHits.filter((x) => x.group_id === g.id).length,
            x: g.x0,
            y: g.y0,
            w: g.x1 - g.x0 + W,
            h: g.y1 - g.y0 + H,
          };
        });
    return [...map].map(([id, list]) => ({
      total: list.length,
      id,
      title: list[0].group_title,
      list,
      count: list.filter((c) => hitIds.has(c.id)).length,
      ...bounds(list),
    }));
  }, [items, hitIds, large, groupData, initialHits, matches, moving]);
  const current =
    moving ||
    items.find((c) => c.id === selected) ||
    initialHits.find((c) => c.id === selected) ||
    initial.find((c) => c.id === selected);
  const allLinks: Line[] = current
    ? areas
        .filter((a) => current.related.includes(a.id))
        .map((a) => ({
          from: { x: current.x + 128, y: current.y + 130 },
          to: { x: a.x + a.w / 2, y: a.y - 20 },
          manual: current.manual_links.includes(a.id),
          reason: a.title,
        }))
    : [];
  const links = more ? allLinks : allLinks.slice(0, 5);
  function jump(next: Camera, remember = true) {
    if (remember && cam.z)
      history.current = [...history.current.slice(-24), cam];
    fly(next);
  }
  function fit(list: Point[], remember = true, max = 1.2, min = 0.05) {
    if (!size.w || !list.length) return;
    const b = bounds(list),
      z = clamp(
        Math.max(min, Math.min((size.w - 68) / b.w, (size.h - 150) / b.h, max)),
      );
    jump(
      {
        x: (size.w - b.w * z) / 2 - b.x * z,
        y: (size.h - b.h * z) / 2 - b.y * z - 6,
        z,
      },
      remember,
    );
  }
  function back() {
    setCrumb("");
    const c = history.current.pop();
    if (c) jump(c, false);
    else fit(all, false);
  }
  function zoom(p: Point, ratio: number, by: Point = { x: 0, y: 0 }) {
    stop();
    setCam((prev) => {
      const z = clamp(prev.z * ratio);
      return {
        x: p.x - ((p.x - prev.x) * z) / prev.z + by.x,
        y: p.y - ((p.y - prev.y) * z) / prev.z + by.y,
        z,
      };
    });
  }
  useLayoutEffect(() => {
    const el = host.current!;
    const resize = new ResizeObserver(() => {
      if (el.clientWidth) setSize({ w: el.clientWidth, h: el.clientHeight });
    });
    resize.observe(el);
    function wheel(e: WheelEvent) {
      e.preventDefault();
      setFollow("");
      const m = wheelMode.current;
      if (
        !e.ctrlKey &&
        !e.metaKey &&
        (e.deltaX !== 0 ||
          m === "pan" ||
          (m === "auto" && e.deltaMode === 0 && Math.abs(e.deltaY) < 4))
      ) {
        setCam((c) => ({ ...c, x: c.x - e.deltaX, y: c.y - e.deltaY }));
        return;
      }
      const rect = el.getBoundingClientRect();
      zoom(
        { x: e.clientX - rect.x, y: e.clientY - rect.y },
        Math.exp(
          -e.deltaY * (e.ctrlKey ? 0.008 : e.deltaMode === 1 ? 0.055 : 0.0017),
        ),
      );
    }
    el.addEventListener("wheel", wheel, { passive: false });
    const down = (e: KeyboardEvent) => {
      if (
        e.code === "Space" &&
        !/INPUT|TEXTAREA|SELECT|BUTTON/.test((e.target as HTMLElement).tagName)
      ) {
        e.preventDefault();
        spaceHeld.current = true;
      }
    };
    const up = () => (spaceHeld.current = false);
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", up);
    return () => {
      resize.disconnect();
      el.removeEventListener("wheel", wheel);
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", up);
    };
  }, []);
  useLayoutEffect(() => {
    if (size.w && size.h && (!cam.z || refit.current) && all.length) {
      refit.current = false;
      fit(all, false);
    }
  }, [size, items, groupData]);
  useEffect(() => {
    if (!cam.z) return;

    const w = W * cam.z;
    setLevel((n) =>
      w >= 220 || (n === 2 && w >= 208)
        ? 2
        : w >= 90 || (n > 0 && w >= 78)
          ? 1
          : 0,
    );
  }, [cam, key]);
  const focused = useRef(0);
  useEffect(() => {
    if (active && focus && focus !== focused.current && current && size.w) {
      focused.current = focus;
      fit([current], true, 1.35);
    }
  }, [focus, active, current, size]);
  const before = useRef<Camera | null>(null);
  useEffect(() => {
    if (reading && current && size.w > 700 && !before.current) {
      stop();
      before.current = cam;
      const left = current.x * cam.z + cam.x,
        top = current.y * cam.z + cam.y;
      if (
        left < 0 ||
        left + W * cam.z > size.w - 400 ||
        top < 32 ||
        top + H * cam.z > size.h - 60
      ) {
        setCam({
          ...cam,
          x: (size.w - 400 - W * cam.z) / 2 - current.x * cam.z,
          y: (size.h - H * cam.z) / 2 - current.y * cam.z,
        });
      }
    } else if (!reading && before.current) {
      setCam(before.current);
      before.current = null;
    }
  }, [reading]);
  function down(e: PointerEvent<HTMLDivElement>) {
    suppress.current = false;
    if (e.button !== 0) return;
    const target = e.target as HTMLElement;
    stop();
    if (target.closest(".mapTools,.groupLabel,.overview,.openSelected")) return;
    velocity.current = { x: 0, y: 0, t: performance.now() };
    const id = target.closest<HTMLElement>("[data-card]")?.dataset.card;
    if (follow) setFollow("");
    const item = spaceHeld.current ? undefined : items.find((c) => c.id === id);
    const p = { x: e.clientX, y: e.clientY };
    pointers.current.set(e.pointerId, p);
    suppress.current = false;
    stop();
    if (pointers.current.size > 1) {
      clearTimeout(drag.current?.timer);
      drag.current = undefined;
      dragPosition.current = undefined;
      cancelAnimationFrame(dragFrame.current);
      dragFrame.current = 0;
      setMoving(undefined);
      suppress.current = true;
      return;
    }
    drag.current = {
      start: p,
      last: p,
      item,
      ready: e.pointerType !== "touch",
      moved: false,
    };
    if (e.pointerType === "touch")
      drag.current.timer = window.setTimeout(() => {
        if (drag.current && !drag.current.moved) drag.current.ready = true;
      }, 420);
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const ws = board.current;
    if (
      ws &&
      online &&
      ws.readyState === 1 &&
      cam.z &&
      performance.now() - lastSent.current > 70
    ) {
      const rect = e.currentTarget.getBoundingClientRect();
      lastSent.current = performance.now();
      ws.send(
        JSON.stringify({
          x: (e.clientX - rect.x - cam.x) / cam.z,
          y: (e.clientY - rect.y - cam.y) / cam.z,
          dragging: Boolean(moving),
        }),
      );
    }
    const pts = pointers.current,
      prev = pts.get(e.pointerId);
    if (!prev) return;
    const p = { x: e.clientX, y: e.clientY };
    pts.set(e.pointerId, p);
    if (pts.size === 2) {
      const other = [...pts.values()].find((x) => x !== p)!;
      const dist = (q: Point) => Math.hypot(other.x - q.x, other.y - q.y);
      const rect = host.current!.getBoundingClientRect();
      zoom(
        {
          x: (other.x + prev.x) / 2 - rect.x,
          y: (other.y + prev.y) / 2 - rect.y,
        },
        dist(p) / Math.max(1, dist(prev)),
        { x: (p.x - prev.x) / 2, y: (p.y - prev.y) / 2 },
      );
      return;
    }
    const d = drag.current;
    if (!d) return;
    const dx = p.x - d.start.x,
      dy = p.y - d.start.y;
    if (!d.moved && Math.hypot(dx, dy) < 6) return;
    if (!d.moved) host.current!.setPointerCapture(e.pointerId);
    d.moved = true;
    suppress.current = true;
    if (d.item && d.ready && !readOnly) {
      dragPosition.current = {
        ...d.item,
        x: d.item.x + dx / cam.z,
        y: d.item.y + dy / cam.z,
      };
      if (!dragFrame.current)
        dragFrame.current = requestAnimationFrame(() => {
          dragFrame.current = 0;
          setMoving(dragPosition.current);
        });
    } else {
      const x = p.x - d.last.x,
        y = p.y - d.last.y;
      const t = performance.now(),
        dt = Math.max(8, t - velocity.current.t);
      velocity.current = {
        x: Math.min(3, Math.max(-3, x / dt)),
        y: Math.min(3, Math.max(-3, y / dt)),
        t,
      };
      setCam((c) => ({ ...c, x: c.x + x, y: c.y + y }));
    }
    d.last = p;
  }
  async function up(e: PointerEvent<HTMLDivElement>) {
    const moving = dragPosition.current;
    cancelAnimationFrame(dragFrame.current);
    dragFrame.current = 0;
    dragPosition.current = undefined;
    if (moving && board.current?.readyState === 1) {
      board.current.send(
        JSON.stringify({ x: moving.x, y: moving.y, dragging: false }),
      );
    }
    pointers.current.delete(e.pointerId);
    const d = drag.current;
    drag.current = undefined;
    clearTimeout(d?.timer);
    if (e.type === "pointercancel") {
      setMoving(undefined);
      return;
    }
    if (d?.moved && !moving && performance.now() - velocity.current.t < 60)
      coast(velocity.current.x, velocity.current.y);
    if (d?.moved && moving) {
      setMoving(moving);
      try {
        await api(
          "/items/" + moving.id + "/placement",
          json("PATCH", { x: moving.x, y: moving.y, version: moving.version }),
        );
        choose(moving.id);
        report("Позиция закреплена");
      } catch (err) {
        report((err as Error).message + " Переместите ещё раз.");
      } finally {
        refresh();
        setMoving(undefined);
      }
    } else if (d?.item && e.pointerType === "touch" && !d.moved) {
      choose(d.item.id);
      open(d.item.id);
    }
  }
  const z = cam.z;
  const visible = (c: Point, w = W, h = H) =>
    c.x * z + cam.x < size.w * 1.18 &&
    c.y * z + cam.y < size.h * 1.18 &&
    (c.x + w) * z + cam.x > -size.w * 0.18 &&
    (c.y + h) * z + cam.y > -size.h * 0.18;
  const stack = (a: { total: number }) =>
    (level === 0 || (large && z * W < 86)) &&
    (large || a.total > 3 || z * W < 70);
  const tiny = level === 0 && z * W < 70;
  const callbacks = useRef({ choose, open, fit });
  callbacks.current = { choose, open, fit };
  // Keep the content of each loaded region stable during camera transforms.
  const nodes = useMemo(
    () =>
      new Map(
        areas.map((a) => [
          a.id,
          stack(a)
            ? null
            : a.list.map((c) => {
                const pos = c;
                return (
                  <button
                    data-card={c.id}
                    key={c.id}
                    className={
                      "tile node " +
                      (selected === c.id ? "selected " : "") +
                      (filtering ? (hitIds.has(c.id) ? "hit" : "dim") : "")
                    }
                    style={{
                      transform: `translate(${pos.x}px, ${pos.y}px)`,
                    }}
                    onClick={(e) => {
                      callbacks.current.choose(c.id);
                      setMore(false);
                      if (e.detail === 0) callbacks.current.open(c.id);
                    }}
                    onDoubleClick={() => callbacks.current.fit([c], true, 1.5)}
                  >
                    {tiny ? (
                      <strong className="compact">{c.title}</strong>
                    ) : (
                      <NodeContent c={c} small={level < 2} />
                    )}
                  </button>
                );
              }),
        ]),
      ),
    [areas, selected, filtering, hitIds, level, tiny, large, overview],
  );
  const shown = areas.filter((a) => visible(a, a.w, a.h)).slice(0, 120);
  return (
    <div
      className="world"
      tabIndex={0}
      aria-label="Карта материалов"
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget) return;
        const delta: Record<string, number[]> = {
          ArrowLeft: [64, 0],
          ArrowRight: [-64, 0],
          ArrowUp: [0, 64],
          ArrowDown: [0, -64],
        };
        if (delta[e.key]) {
          e.preventDefault();
          const [x, y] = delta[e.key];
          setCam((c) => ({ ...c, x: c.x + x, y: c.y + y }));
        }
        if (["+", "-", "="].includes(e.key))
          zoom({ x: size.w / 2, y: size.h / 2 }, e.key === "-" ? 0.8 : 1.25);
      }}
      ref={host}
      data-camera={JSON.stringify(cam)}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onClickCapture={(e) => {
        if (suppress.current && e.detail !== 0) {
          suppress.current = false;
          e.stopPropagation();
        }
      }}
      onClick={(e) => {
        if (e.target === host.current) choose("");
      }}
    >
      {peers.map((p) => (
        <div
          key={p.peer}
          className="peer"
          data-peer={p.peer}
          style={{ left: p.x * z + cam.x, top: p.y * z + cam.y }}
        >
          {p.dragging && (
            <div className="ghost" style={{ width: W * z, height: H * z }} />
          )}
          ➤ <span>{p.name}</span>
        </div>
      ))}
      {!!peers.length && (
        <div className="followers mapTools">
          {peers.map((p) => (
            <button
              key={p.peer}
              onClick={() => setFollow(follow === p.peer ? "" : p.peer)}
            >
              {follow === p.peer ? "Не следовать" : "Следовать"} · {p.name}
            </button>
          ))}
        </div>
      )}
      {crumb && (
        <div className="mapTools breadcrumbs">
          <button
            onClick={() => {
              setCrumb("");
              fit(all);
            }}
          >
            Вся карта
          </button>
          {groupData
            .filter(
              (g) => g.id === groupData.find((x) => x.id === crumb)?.parent_id,
            )
            .map((g) => (
              <button
                key={g.id}
                onClick={() => {
                  setCrumb(g.id);
                  fit([
                    { x: g.x0, y: g.y0 },
                    { x: g.x1, y: g.y1 },
                  ]);
                }}
              >
                {g.title}
              </button>
            ))}
          <span>› {groupData.find((g) => g.id === crumb)?.title}</span>
        </div>
      )}
      <Surfaces
        areas={shown.filter((a) => !stack(a))}
        cam={cam}
        links={links}
      />
      {shown.map((a) => {
        const overview = stack(a);
        const label =
          a.title + " · " + (filtering ? a.count + " из " : "") + a.total;
        return (
          <div key={a.id}>
            <button
              className={overview ? "overview" : "groupLabel"}
              style={{
                left: (a.x + (overview ? a.w / 2 : 0)) * z + cam.x,
                top: (a.y + (overview ? a.h / 2 : 0)) * z + cam.y,
              }}
              onClick={() => {
                setCrumb(a.id);
                fit(
                  [
                    { x: a.x, y: a.y },
                    { x: a.x + a.w - W, y: a.y + a.h - H },
                  ],
                  true,
                  1.2,
                  0.36,
                );
              }}
            >
              {label}
              {overview && (
                <div>
                  {(
                    groupData
                      .find((g) => g.id === a.id)
                      ?.samples?.map(
                        (cover) => ({ id: cover, cover }) as Card,
                      ) || a.list.slice(0, 3)
                  ).map((c) => (
                    <Preview key={c.id} c={c} small />
                  ))}
                </div>
              )}
            </button>
            {!overview && (
              <div
                className="cardLayer"
                style={{
                  transform: `translate(${cam.x}px, ${cam.y}px) scale(${z})`,
                }}
              >
                {nodes.get(a.id)}
              </div>
            )}
          </div>
        );
      })}
      {current && (
        <div
          className="openSelected"
          style={{
            left: Math.max(
              86,
              Math.min(size.w - 86, (current.x + W / 2) * z + cam.x),
            ),
            top: Math.max(
              10,
              Math.min(size.h - 116, (current.y + H) * z + cam.y + 9),
            ),
            bottom: "auto",
          }}
        >
          <button className="primary" onClick={() => open(current.id)}>
            {current.pinned && <Pin />}Открыть
          </button>
          {links.map((l) => (
            <small key={l.reason}>
              {l.manual ? "В подборке" : "Предложено"} · {l.reason}
            </small>
          ))}
          {links.length < allLinks.length && (
            <button onClick={() => setMore(true)}>Все связи</button>
          )}
        </div>
      )}
      <div className="mapTools left">
        <MapOptions
          space={space}
          readOnly={readOnly}
          wheel={wheelMode}
          report={report}
          updated={() => {
            refit.current = true;
            refresh();
          }}
        />
        <button title="Назад" aria-label="Назад" onClick={back}>
          <ArrowLeft />
        </button>
        <button
          title="Вся карта"
          aria-label="Вся карта"
          onClick={() => {
            setCrumb("");
            fit(all);
          }}
        >
          <Scan />
          <span>Вся карта</span>
        </button>
        <button
          aria-label="К выделению"
          title="К выделению"
          disabled={!current && !hits.length}
          onClick={() => fit(current ? [current] : hits)}
        >
          <LocateFixed />
        </button>
      </div>
      <div className="mapTools right">
        <button
          aria-label="Уменьшить"
          onClick={() => zoom({ x: size.w / 2, y: size.h / 2 }, 0.8)}
        >
          <Minus />
        </button>
        {Math.round(z * 100)}%
        <button
          aria-label="Увеличить"
          onClick={() => zoom({ x: size.w / 2, y: size.h / 2 }, 1.25)}
        >
          <Plus />
        </button>
      </div>
    </div>
  );
}
