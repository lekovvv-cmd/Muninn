import { lazy, Suspense, useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Bird,
  Plus,
  Search,
  LayoutGrid,
  Map as MapIcon,
  Filter,
  X,
  ChevronDown,
  ArrowLeft,
  Layers,
  Highlighter,
} from "lucide-react";
import { Sharing, SignIn, receive, bindDevice, type Session } from "./Accounts";
import { api, json, load, buckets, type List } from "./data";
import { Capture, type Input } from "./Capture";
import { useImports } from "./Imports";
import { Tile } from "./Card";
import { Reader } from "./Reader";
import "@fontsource-variable/inter";
import "./style.css";

const World = lazy(() => import("./Map"));
const blank: List = {
  items: [],
  groups: [],
  filters: [],
  total: 0,
  next_cursor: null,
};
function App() {
  const [account, setAccount] = useState<Session>(),
    [message, show] = useState("");
  const [space, setSpace] = useState(
    localStorage.getItem("muninn.space") || "personal",
  );
  useEffect(() => {
    async function loadAccount() {
      if (location.hash.startsWith("#join=")) {
        const code = location.hash.slice(6);
        history.replaceState(null, "", location.pathname);
        try {
          await api("/join", json("POST", { code }));
        } catch (e) {
          show((e as Error).message);
        }
      }
      const user = await api<Session>("/session");
      if (user.role !== "owner") setSpace(user.space_id);
      else if (
        location.search.includes("draft=") ||
        !["personal", "shared", "demo"].includes(space)
      )
        setSpace("personal");
      try {
        await bindDevice(user);
      } catch {
        show("Не удалось подключить локальное хранилище");
      }
      setAccount(user);
    }
    void loadAccount().catch((e) => show(e.message));
    if ("serviceWorker" in navigator)
      void navigator.serviceWorker.register("/sw.js").catch(() => {});
  }, []);
  if (!account)
    return (
      <main className="center">
        {message ? (
          <button onClick={() => location.reload()}>
            {message} · Повторить
          </button>
        ) : (
          "Открываю коллекцию…"
        )}
      </main>
    );
  if (account.role === "unpaired") return <SignIn error={message} />;
  return (
    <Library
      session={account}
      key={space}
      space={space}
      change={(s) => {
        if (account.role === "owner") {
          localStorage.setItem("muninn.space", s);
          setSpace(s);
        }
      }}
    />
  );
}

function Library({
  space,
  change,
  session,
}: {
  space: string;
  change: (s: string) => void;
  session: Session;
}) {
  const readOnly = session.role === "viewer";
  const shared = space === "shared";
  const board = useRef<WebSocket | null>(null);
  const [online, setOnline] = useState(false);
  const [service, setService] = useState<{ profile: string; worker: string }>();
  useEffect(() => {
    let live = true;
    const update = () =>
      api<{ profile: string; worker: string }>("/health")
        .then((h) => {
          if (live) setService(h);
        })
        .catch(() => {});
    update();
    const timer = setInterval(update, 10000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, []);
  const automatic = space === "personal" && !!session.automatic;
  const demo = space === "demo";
  const [map, setMap] = useState(
    () =>
      window.innerWidth > 700 &&
      localStorage.getItem("muninn.view." + space) === "map",
  );
  const [selected, choose] = useState(""),
    [reader, read] = useState(""),
    [collect, setCollect] = useState(false),
    [focus, locate] = useState(0);
  const [q, setQ] = useState(""),
    [group, setGroup] = useState(""),
    [tick, setTick] = useState(0);
  const [data, setData] = useState<List>(blank),
    [results, setResults] = useState<List>(blank),
    [ready, setReady] = useState(false);
  const [error, setError] = useState(""),
    [toast, report] = useState(""),
    [capture, add] = useState<Input | null>(null);
  const search = useRef<HTMLInputElement>(null),
    gallery = useRef<HTMLDivElement>(null);
  const saved = useRef({ selected: "", q: "", group: "" });
  const filter = q.trim();
  const [editingGroup, editGroup] = useState(false);
  const [shownCount, setShownCount] = useState(100);
  const count = shownCount;
  useEffect(() => setShownCount(100), [filter, group, space]);
  const refresh = () => setTick((t) => t + 1);
  const { enqueue, panel } = useImports(space, shown, refresh);
  const priorFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!reader && priorFocus.current?.isConnected)
      priorFocus.current.focus({ preventScroll: true });
  }, [reader]);
  useEffect(() => {
    if (space !== "personal" || readOnly) return;
    let busy = false,
      closed = false;
    async function flush() {
      if (busy || closed) return;
      busy = true;
      try {
        const draft = await receive(session, enqueue);
        if (draft && !closed) add(draft);
      } catch (e) {
        if (!closed) report((e as Error).message);
      } finally {
        busy = false;
      }
    }
    void flush();
    window.addEventListener("online", flush);
    return () => {
      closed = true;
      window.removeEventListener("online", flush);
    };
  }, [space]);
  useEffect(() => {
    if (!shared && session.role === "owner") return;
    let stopped = false,
      timer = 0;
    function connect() {
      if (stopped) return;
      const ws = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/api/v1/live",
      );
      board.current = ws;
      ws.onmessage = (e) => {
        const msg = JSON.parse(e.data);
        if (msg.revision || msg.connected) {
          setOnline(true);
          refresh();
        }
      };
      ws.onclose = (e) => {
        if (stopped) return;
        setOnline(false);
        if (e.code === 4403) {
          location.reload();
          return;
        }
        timer = window.setTimeout(connect, 1800);
      };
    }
    if (shared) connect();
    const auth =
      session.role === "owner"
        ? 0
        : window.setInterval(() => {
            api<Session>("/session")
              .then((s) => {
                if (s.id !== session.id) location.reload();
              })
              .catch(() => {});
          }, 4000);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(auth);
      board.current?.close();
      board.current = null;
    };
  }, []);

  function view(next: boolean) {
    setMap(next);
    setCollect(false);
    localStorage.setItem("muninn.view." + space, next ? "map" : "gallery");
  }
  function open(id: string) {
    priorFocus.current = document.activeElement as HTMLElement;
    choose(id);
    read(id);
  }
  function gather() {
    saved.current = { selected, q, group };
    setCollect(true);
  }
  function restore() {
    setCollect(false);
    choose(saved.current.selected);
    setQ(saved.current.q);
    setGroup(saved.current.group);
  }
  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    load(space, "", count, controller.signal)
      .then((r) => {
        if (live) {
          setData(r);
          setReady(true);
          setError("");
        }
      })
      .catch((e) => {
        if (live) {
          setError(e.message);
          setData((old) => ({ ...old }));
        }
      });
    return () => {
      live = false;
      controller.abort();
    };
  }, [space, tick, count]);
  useEffect(() => {
    if (!filter && !group) return;
    const controller = new AbortController();
    let live = true;
    const t = setTimeout(
      () =>
        load(space, filter, count, controller.signal, group)
          .then(async (r) => {
            if (!live) return;
            setResults(r);
            if (r.semantic_possible) {
              const richer = await load(
                space,
                filter,
                count,
                controller.signal,
                group,
                true,
              );
              if (live) setResults(richer);
            }
          })
          .catch((e) => {
            if (live) setError(e.message);
          }),
      70,
    );
    return () => {
      live = false;
      clearTimeout(t);
      controller.abort();
    };
  }, [space, filter, group, tick, count]);
  useEffect(() => {
    if (data.items.some((c) => ["queued", "running"].includes(c.state))) {
      const timer = setTimeout(refresh, 550);
      return () => clearTimeout(timer);
    }
  }, [data, error]);
  useEffect(() => {
    if (toast) {
      const timer = setTimeout(() => report(""), 3000);
      return () => clearTimeout(timer);
    }
  }, [toast]);
  const found = filter || group ? results : data;
  const hits = found.items;
  const filtering = !!(filter || group);
  useEffect(() => {
    function keys(e: KeyboardEvent) {
      const input = /INPUT|TEXTAREA|SELECT/.test(
        (e.target as HTMLElement).tagName,
      );
      if (e.key === "Escape") {
        if (capture) add(null);
        else if (collect) restore();
        else if (filtering) {
          setQ("");
          setGroup("");
        } else choose("");
      } else if (!capture && !reader) {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          search.current?.focus();
          search.current?.select();
        } else if (
          e.key === "Enter" &&
          !input &&
          selected &&
          (e.target as HTMLElement).tagName !== "BUTTON"
        )
          open(selected);
      }
    }
    function editable(target: EventTarget | null) {
      return (
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          !!target.closest(
            "input,textarea,select,dialog,[contenteditable=true]",
          ))
      );
    }
    function take(e: ClipboardEvent | DragEvent, d: DataTransfer | null) {
      if (
        reader ||
        capture ||
        editingGroup ||
        readOnly ||
        editable(e.target) ||
        !d
      )
        return;
      const files = Array.from(d.files),
        text =
          d.getData("text/uri-list").split("\\n")[0] || d.getData("text/plain");
      if (!files.length && !text.trim()) return;
      e.preventDefault();
      const input = files.length ? { files } : { text };
      if (automatic) enqueue(input);
      else add(input);
    }
    function paste(e: ClipboardEvent) {
      take(e, e.clipboardData);
    }
    function drop(e: DragEvent) {
      if (!editable(e.target)) e.preventDefault();
      take(e, e.dataTransfer);
    }
    function over(e: DragEvent) {
      if (!editable(e.target)) e.preventDefault();
    }
    window.addEventListener("keydown", keys);
    window.addEventListener("paste", paste);
    window.addEventListener("drop", drop);
    window.addEventListener("dragover", over);
    return () => {
      window.removeEventListener("keydown", keys);
      window.removeEventListener("paste", paste);
      window.removeEventListener("drop", drop);
      window.removeEventListener("dragover", over);
    };
  }, [reader, capture, selected, collect, filtering, editingGroup, automatic]);
  function shown(id: string, show: boolean) {
    add(null);
    refresh();
    setQ("");
    setGroup("");
    setCollect(false);
    choose(id);
    if (show) read(id);
    else {
      gallery.current?.scrollTo(0, 0);
      if (map) locate((t) => t + 1);
    }
  }
  const empty = ready && !data.items.length;
  const grid = !map || collect;
  return (
    <div className={"shell" + (readOnly ? " readonly" : "")}>
      <header>
        <div className="brand">
          <Bird size={30} strokeWidth={2.2} />
          <b>Muninn</b>
        </div>
        <label className="space select">
          <select
            aria-label="Пространство"
            disabled={session.role !== "owner"}
            value={space}
            onChange={(e) => change(e.target.value)}
          >
            {!shared || session.role === "owner" ? (
              <option value="personal">Личное</option>
            ) : null}
            {(shared || session.role === "owner") && (
              <option value="shared">Общая доска</option>
            )}
            {session.role === "owner" && <option value="demo">Демо</option>}
          </select>
          <ChevronDown />
        </label>
        <div className="search">
          <Search />
          <input
            ref={search}
            type="text"
            aria-label="Поиск"
            title="Поиск по тексту. Фильтры — источник:видео, автор:Лена, от:2026-01-01, до:2026-12-31"
            maxLength={500}
            placeholder="Поиск по материалам"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && hits.length) {
                search.current?.blur();
                choose(hits[0].id);
                if (!grid) locate((t) => t + 1);
                else open(hits[0].id);
              }
            }}
          />
          {q ? (
            <button aria-label="Очистить" onClick={() => setQ("")}>
              <X />
            </button>
          ) : (
            <kbd>Ctrl K</kbd>
          )}
        </div>
        {automatic && (
          <span
            className="cloud"
            title="Авторазбор отправляет содержимое в облачную сессию ChatGPT"
          >
            Облако · Luna
          </span>
        )}
        <Sharing session={session} />
        <button className="primary add" onClick={() => add({})}>
          <Plus />
          Добавить
        </button>
      </header>
      <div className="toolbar">
        <div className="row">
          <div className="segments">
            <button aria-pressed={!map} onClick={() => view(false)}>
              <LayoutGrid />
              Галерея
            </button>
            <button aria-pressed={map} onClick={() => view(true)}>
              <MapIcon />
              Карта
            </button>
          </div>
          {shared && (
            <small className="presence">
              {online ? "В сети" : "Синхронизация…"}
            </small>
          )}
          {demo && <small className="demo">Демо · готовые ответы</small>}
          {collect ? (
            <button className="plain" onClick={restore}>
              <ArrowLeft />
              Вернуться
            </button>
          ) : map && filtering ? (
            <div className="actions">
              <span>
                <Highlighter size={16} />
                Подсвечено · {found.total}
              </span>
              <button className="primary" onClick={gather}>
                <Layers />
                Собрать
              </button>
            </div>
          ) : null}
          <label className="select group">
            <Filter />
            <select
              aria-label="Фильтр по группе"
              value={group}
              onChange={(e) => setGroup(e.target.value)}
            >
              <option value="">Все группы</option>
              {data.groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.parent_id
                    ? data.groups.find((x) => x.id === g.parent_id)?.title +
                      " / "
                    : ""}
                  {g.title}
                </option>
              ))}
            </select>
            <ChevronDown />
          </label>
          {group &&
            !readOnly &&
            data.groups.find((g) => g.id === group)?.title !== "Недавние" && (
              <button className="plain" onClick={() => editGroup(true)}>
                Группа
              </button>
            )}
        </div>
        {editingGroup &&
          data.groups
            .filter((g) => g.id === group)
            .map((g) => (
              <div key={g.id} className="overlay">
                <form
                  className="capture"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const form = new FormData(e.currentTarget);
                    try {
                      await api(
                        "/spaces/" + space + "/groups/" + g.id,
                        json("PATCH", {
                          title: form.get("title"),
                          parent: form.get("parent") || null,
                          pinned: form.has("pinned"),
                          version: g.version,
                        }),
                      );
                      editGroup(false);
                      refresh();
                    } catch (err) {
                      report((err as Error).message);
                    }
                  }}
                >
                  <div className="row">
                    <h2>Настройки группы</h2>
                    <button
                      type="button"
                      onClick={() => editGroup(false)}
                      aria-label="Закрыть"
                    >
                      <X />
                    </button>
                  </div>
                  <label>
                    Название группы
                    <input
                      name="title"
                      defaultValue={g.title}
                      required
                      maxLength={80}
                    />
                  </label>
                  <label>
                    Вложить в
                    <select name="parent" defaultValue={g.parent_id || ""}>
                      <option value="">Верхний уровень</option>
                      {data.groups
                        .filter((x) => x.id !== group && x.title !== "Недавние")
                        .map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.title}
                          </option>
                        ))}
                    </select>
                  </label>
                  {!g.pinned &&
                    !g.parent_id &&
                    data.groups
                      .filter(
                        (x) =>
                          x.id !== g.id &&
                          !x.parent_id &&
                          !x.pinned &&
                          x.title !== "Недавние" &&
                          x.title
                            .toLowerCase()
                            .split(/\s+/)
                            .some(
                              (t) =>
                                t.length >= 4 &&
                                g.title
                                  .toLowerCase()
                                  .includes(
                                    t.slice(0, Math.max(4, t.length - 2)),
                                  ),
                            ),
                      )
                      .slice(0, 2)
                      .map((x) => (
                        <button
                          className="plain"
                          type="button"
                          key={x.id}
                          onClick={(event) => {
                            const parent =
                              event.currentTarget.form?.elements.namedItem(
                                "parent",
                              ) as HTMLSelectElement;
                            parent.value = x.id;
                            parent.focus();
                          }}
                        >
                          Объединить с «{x.title}» как подгруппу
                        </button>
                      ))}
                  <label className="autoSetting">
                    <input
                      type="checkbox"
                      name="pinned"
                      defaultChecked={g.pinned}
                    />{" "}
                    Закрепить группу
                  </label>
                  <div className="row">
                    <button
                      type="button"
                      className="plain"
                      onClick={async () => {
                        try {
                          await api(
                            "/spaces/" + space + "/groups/" + g.id + "/undo",
                            { method: "POST" },
                          );
                          editGroup(false);
                          refresh();
                        } catch (err) {
                          report((err as Error).message);
                        }
                      }}
                    >
                      Отменить изменение
                    </button>
                    <button className="primary">Сохранить</button>
                  </div>
                </form>
              </div>
            ))}
        {filtering && (
          <div className="chips">
            {filter &&
              results.filters.map((part, j) => (
                <button
                  key={j}
                  onClick={() => setQ(q.replace(part, "").trim())}
                >
                  {part}
                  <X />
                </button>
              ))}
            {group && (
              <button onClick={() => setGroup("")}>
                {data.groups.find((g) => g.id === group)?.title}
                <X />
              </button>
            )}
            <small>Найдено · {found.total}</small>
          </div>
        )}
      </div>
      {automatic && service && service.worker !== "ready" && (
        <div className="pausedNotice">
          Можно сохранять. Разбор на паузе.{" "}
          {(
            {
              offline: "Обработчик отключён",
              login: "Нужен вход в ChatGPT",
              cli: "Codex не найден",
              isolation: "Недоступна изоляция Codex",
              quota: "Квота исчерпана",
              model: "GPT-6 Luna недоступна",
            } as Record<string, string>
          )[service.worker] || "Нет связи с моделью"}
        </div>
      )}
      {automatic && data.items.some((c) => c.state === "paused") && (
        <div role="alert">
          Очередь на паузе из-за квоты. После её обновления повторите разбор
          приостановленной карточки.
        </div>
      )}
      {error && (
        <div role="alert">
          {error}
          <button onClick={refresh}>Повторить</button>
        </div>
      )}
      <main>
        {!ready && !error && <p className="center">Открываю коллекцию…</p>}
        {empty && readOnly && (
          <p className="center">Пока нет общих материалов</p>
        )}
        {empty && !readOnly && (
          <div className="center">
            <Capture
              automatic={automatic}
              initial={{}}
              space={space}
              enqueue={enqueue}
              demo={() => change("demo")}
            />
          </div>
        )}
        {ready && !empty && (
          <>
            {map && (
              <div className="mapContainer" hidden={collect}>
                <Suspense fallback={<p>Загружаю карту…</p>}>
                  <World
                    groupData={data.groups}
                    query={filter}
                    chosenGroup={group}
                    matches={found.group_matches}
                    board={board}
                    online={online}
                    readOnly={readOnly}
                    items={data.items}
                    hits={hits}
                    filtering={filtering}
                    selected={selected}
                    choose={choose}
                    open={open}
                    space={space}
                    refresh={refresh}
                    report={report}
                    focus={focus}
                    active={!collect}
                    reading={!!reader && !collect}
                  />
                </Suspense>
              </div>
            )}
            <div className="scroll" ref={gallery} hidden={!grid}>
              <div className="gallery">
                {(filter ? buckets : ["Недавние"]).map((name) => {
                  const rows = filter
                    ? hits.filter((c) => c.bucket === name)
                    : hits;
                  if (!rows.length) return null;
                  return (
                    <section key={name}>
                      <h2>
                        {name}{" "}
                        <span>
                          {!filter && !group ? found.total : rows.length}
                        </span>
                      </h2>
                      <div className="grid">
                        {rows.map((c) => (
                          <button
                            key={c.id}
                            data-card={c.id}
                            className={
                              "tile " + (selected === c.id ? "selected" : "")
                            }
                            onClick={() => open(c.id)}
                          >
                            <Tile c={c} />
                          </button>
                        ))}
                      </div>
                    </section>
                  );
                })}
                {found.next_cursor != null && grid && (
                  <button
                    className="plain more"
                    onClick={() => setShownCount((n) => n + 100)}
                  >
                    Показать ещё · {found.items.length} из {found.total}
                  </button>
                )}
              </div>
            </div>
            {!hits.length && filtering && (
              <div className="noresult">
                Совпадений по всем условиям нет
                <button
                  className="link"
                  onClick={() => {
                    setQ("");
                    setGroup("");
                    search.current?.focus();
                  }}
                >
                  Изменить фильтры
                </button>
              </div>
            )}
          </>
        )}
      </main>
      <nav>
        <button aria-pressed={!map} onClick={() => view(false)}>
          <LayoutGrid />
          Недавние
        </button>
        <button className="mobileAdd" onClick={() => add({})}>
          <Plus />
          Добавить
        </button>
        <button aria-pressed={map} onClick={() => view(true)}>
          <MapIcon />
          Карта
        </button>
      </nav>
      {reader && (
        <>
          <div className="dismiss" onClick={() => read("")} />
          <Reader
            key={reader}
            readOnly={readOnly}
            personal={space === "personal"}
            id={reader}
            groups={data.groups}
            card={
              hits.find((c) => c.id === reader) ||
              data.items.find((c) => c.id === reader)
            }
            close={() => read("")}
            refresh={refresh}
            deleted={() => {
              read("");
              choose("");
              refresh();
              report("Материал удалён");
            }}
            locate={() => {
              read("");
              view(true);
              locate((t) => t + 1);
            }}
          />
        </>
      )}
      {capture && !readOnly && (
        <div
          className="overlay"
          onClick={(e) => {
            if (e.target === e.currentTarget) add(null);
          }}
        >
          <Capture
            automatic={automatic}
            key={capture.files?.map((f) => f.name).join() || capture.text}
            initial={capture}
            space={space}
            enqueue={enqueue}
            demo={() => change("demo")}
            onClose={() => add(null)}
          />
        </div>
      )}
      {panel}
      {toast && <div role="status">{toast}</div>}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
