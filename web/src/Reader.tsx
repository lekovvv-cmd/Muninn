import { useEffect, useState, useRef } from "react";
import {
  X,
  Trash2,
  Pencil,
  Plus,
  RefreshCw,
  MapPin,
  ImagePlus,
  ChevronRight,
  ExternalLink,
} from "lucide-react";
import {
  roles,
  root,
  api,
  json,
  fileBody,
  status,
  type Card,
  type Ingredient,
  type Full,
  type Group,
} from "./data";

function Editor({
  card,
  groups,
  close,
  save,
}: {
  card: Full;
  groups: Group[];
  close: () => void;
  save: (changes: unknown) => Promise<void>;
}) {
  const f = card.fields;
  const [kind, setKind] = useState(card.kind);
  const clean = (f.ingredients || []).map(({ name, amount_text, role }) => ({
    name,
    amount_text,
    role,
  }));
  const [rows, setRows] = useState<Ingredient[]>(clean);
  function update(i: number, part: Partial<Ingredient>) {
    setRows(rows.map((x, j) => (i === j ? { ...x, ...part } : x)));
  }
  const names = card.placements
    .slice(1)
    .map((g) => g.title)
    .join(", ");
  return (
    <form
      className="editor"
      onSubmit={async (e) => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const changes: { field_path: string; value: unknown }[] = [];
        function diff(field_path: string, v: unknown, old: unknown) {
          if (JSON.stringify(v) !== JSON.stringify(old))
            changes.push({ field_path, value: v });
        }
        diff("title", data.get("title"), card.title);
        diff("kind", kind, card.kind);
        diff("group", data.get("group"), card.placements[0].title);
        diff(
          "collections",
          String(data.get("collections"))
            .split(",")
            .map((n) => n.trim())
            .filter(Boolean),
          names ? names.split(", ") : [],
        );
        if (kind === "recipe") {
          diff("ingredients", rows, clean);
          diff(
            "composition",
            data.get("composition"),
            f.composition || "unknown",
          );
          diff(
            "minutes",
            data.get("minutes") ? Number(data.get("minutes")) : null,
            f.minutes ?? null,
          );
        }
        if (!changes.length) close();
        else await save({ revision: card.revision, corrections: changes });
      }}
    >
      <label>
        Название
        <input
          name="title"
          defaultValue={card.title}
          required
          maxLength={250}
        />
      </label>
      <div className="pair">
        <label>
          Тип
          <select
            aria-label="Тип"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <option value="note">Заметка</option>
            <option value="recipe">Рецепт</option>
          </select>
        </label>
        <label>
          Группа
          <input
            list="groups"
            name="group"
            defaultValue={card.placements[0].title}
            maxLength={80}
            required
          />
        </label>
      </div>
      <datalist id="groups">
        {groups.map((g) => (
          <option key={g.id}>{g.title}</option>
        ))}
      </datalist>
      <label>
        Подборки через запятую
        <input
          name="collections"
          defaultValue={names}
          placeholder="Например, На выходные"
        />
      </label>
      {kind === "recipe" && (
        <>
          <div className="pair">
            <label>
              Состав
              <select
                aria-label="Состав"
                name="composition"
                defaultValue={f.composition || "unknown"}
              >
                <option value="unknown">Неизвестен</option>
                <option value="partial">Неполный</option>
                <option value="complete">Полный</option>
              </select>
            </label>
            <label>
              Время, мин
              <input
                name="minutes"
                type="number"
                min={0}
                max={99999}
                defaultValue={f.minutes ?? ""}
              />
            </label>
          </div>
          {rows.map((row, i) => (
            <div className="ingredientEdit" key={i}>
              <input
                required
                placeholder="Ингредиент"
                aria-label="Ингредиент"
                value={row.name}
                onChange={(e) => update(i, { name: e.target.value })}
              />
              <input
                placeholder="Кол-во"
                aria-label="Количество"
                value={row.amount_text || ""}
                onChange={(e) =>
                  update(i, { amount_text: e.target.value || null })
                }
              />
              <button
                type="button"
                aria-label="Убрать ингредиент"
                onClick={() => setRows(rows.filter((_, j) => i !== j))}
              >
                <X />
              </button>
              <select
                aria-label="Роль"
                value={row.role}
                onChange={(e) =>
                  update(i, { role: e.target.value as Ingredient["role"] })
                }
              >
                {Object.entries(roles).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
          ))}
          <button
            type="button"
            className="plain"
            onClick={() =>
              setRows([
                ...rows,
                { name: "", role: "included", amount_text: null },
              ])
            }
          >
            <Plus />
            Ингредиент
          </button>
        </>
      )}
      <div className="row">
        <button type="button" onClick={close}>
          Отмена
        </button>
        <button className="primary">Сохранить</button>
      </div>
    </form>
  );
}

type Props = {
  readOnly: boolean;
  personal: boolean;
  id: string;
  groups: Group[];
  card?: Card;
  close: () => void;
  refresh: () => void;
  locate: () => void;
  deleted: () => void;
};
const recent = new Map<string, Full>();
export function Reader({
  readOnly,
  personal,
  id,
  groups,
  card,
  close,
  refresh,
  locate,
  deleted,
}: Props) {
  const cached = recent.get(id);
  const [data, setData] = useState<Full | undefined>(
      cached &&
        card &&
        cached.revision === card.revision &&
        cached.state === card.state
        ? cached
        : undefined,
    ),
    [caption, setCaption] = useState(""),
    [editing, setEditing] = useState(false),
    [error, setError] = useState(""),
    [focus, setFocus] = useState(""),
    [confirm, setConfirm] = useState(false),
    [busy, setBusy] = useState(false);
  const path = "/items/" + id;
  const source = useRef<HTMLDivElement>(null);
  const pane = useRef<HTMLElement>(null);
  useEffect(() => {
    let active = true;
    api<Full>(path)
      .then((d) => {
        if (active) {
          setData(d);
          if (d.state === "ready" || d.state === "manual") {
            recent.set(id, d);
            if (recent.size > 12) recent.delete(recent.keys().next().value!);
          }
        }
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, [path, card?.revision, card?.state]);
  useEffect(() => {
    function esc(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopImmediatePropagation();
        if (confirm) setConfirm(false);
        else if (editing) setEditing(false);
        else if (focus) setFocus("");
        else close();
      }
    }
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  }, [confirm, editing, focus, close]);
  async function change(url: string, options: RequestInit) {
    setBusy(true);
    setError("");
    try {
      await api(path + url, options);
      if (options.method === "DELETE") {
        recent.delete(id);
        deleted();
        return;
      }
      setData(await api<Full>(path));
      setEditing(false);
      setFocus("");
      refresh();
      pane.current?.scrollTo(0, 0);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function show(ref?: string) {
    setFocus(ref || "source");
    requestAnimationFrame(() => {
      if (window.innerWidth < 900)
        source.current?.scrollIntoView({ block: "start" });
      else source.current?.scrollTo(0, 0);
    });
  }
  const f = data?.fields;
  const evidence = f?.evidence?.find((e) => e.id === focus);
  const manual = (p: string) =>
    data?.corrections.some((c) => c.field_path === p);
  return (
    <aside ref={pane} aria-label="Материал">
      <div className="row sticky">
        <button onClick={locate}>
          <MapPin />
          На карте
        </button>
        {data && !editing && (
          <button className="link" onClick={() => show()}>
            Источник
          </button>
        )}
        <button aria-label="Закрыть" onClick={close}>
          <X />
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && f && (
        <>
          {editing ? (
            <>
              <Editor
                card={data}
                groups={groups}
                close={() => setEditing(false)}
                save={(body) => change("", json("PATCH", body))}
              />
              <div className="source proof">
                <h3>Источник</h3>
                {data.source_url && (
                  <a target="_blank" rel="noreferrer" href={data.source_url}>
                    {data.source_url}
                  </a>
                )}
                {data.origin_info?.media && (
                  <div className="sourceReport">
                    <strong>
                      {data.origin_info.media === "video"
                        ? "Видео сохранено"
                        : "Ссылка сохранена"}
                    </strong>
                    {data.origin_info.site && (
                      <span>{data.origin_info.site}</span>
                    )}
                    {data.origin_info.title && (
                      <span>{data.origin_info.title}</span>
                    )}
                    {data.origin_info.description && (
                      <span>Описание получено</span>
                    )}
                    {data.origin_info.article && (
                      <span>Текст страницы получен</span>
                    )}
                    {data.origin_info.subtitles && (
                      <span>Субтитры получены</span>
                    )}
                    {data.origin_info.media === "link" && (
                      <span>Видеофайл не загружен</span>
                    )}
                    {data.origin_info.frames && (
                      <span>
                        Кадров для разбора · {data.origin_info.frames}
                      </span>
                    )}
                    {data.origin_info.speech && (
                      <span>
                        {data.origin_info.speech === "recognized"
                          ? "Речь распознана на компьютере"
                          : data.origin_info.speech === "silent"
                            ? "Речь не обнаружена"
                            : "Распознавание речи недоступно"}
                      </span>
                    )}
                    {data.origin_info.issue && (
                      <span className="warn">{data.origin_info.issue}</span>
                    )}
                  </div>
                )}
                {data.raw_text && <p className="original">{data.raw_text}</p>}
                {data.origin_info?.speech === "recognized" && !readOnly && (
                  <details className="imports">
                    <summary>Исправить расшифровку</summary>
                    <textarea
                      defaultValue={data.raw_text || ""}
                      aria-label="Расшифровка"
                      onChange={(e) => setCaption(e.target.value)}
                    />
                    <button
                      className="plain"
                      disabled={busy || !caption.trim()}
                      onClick={() =>
                        change(
                          "/source",
                          json("POST", {
                            text: caption,
                            revision: data.revision,
                          }),
                        )
                      }
                    >
                      Сохранить текст
                    </button>
                  </details>
                )}
                {data.assets
                  .filter((a) => a.mime.startsWith("image/"))
                  .map((a) => (
                    <img
                      key={a.id}
                      src={root + "/assets/" + a.id}
                      alt="Оригинал"
                    />
                  ))}
              </div>
            </>
          ) : (
            <>
              <div className="row">
                <small>
                  {data.kind === "note" ? "Заметка" : "Рецепт"} ·{" "}
                  {data.placements[0].title}
                </small>
                {!readOnly && (
                  <button className="link" onClick={() => setEditing(true)}>
                    <Pencil />
                    Исправить
                  </button>
                )}
              </div>
              <h2>{data.title}</h2>
              {data.placements.slice(1).map((g) => (
                <button
                  className="plain"
                  key={g.group_id}
                  disabled={readOnly}
                  title="Убрать из подборки"
                  onClick={() =>
                    change(
                      "",
                      json("PATCH", {
                        revision: data.revision,
                        corrections: [
                          {
                            field_path: "collections",
                            value: data.placements
                              .slice(1)
                              .filter((t) => t !== g)
                              .map((t) => t.title),
                          },
                        ],
                      }),
                    )
                  }
                >
                  {g.title}
                  <X />
                </button>
              ))}
              {data.analysis && (
                <details>
                  <summary>Подробности разбора</summary>
                  {data.analysis && (
                    <p className="muted">
                      {data.analysis.provider === "fixture"
                        ? "Демонстрационный ответ · fixture"
                        : "Облачная модель через локальный CLI · " +
                          data.analysis.model}
                    </p>
                  )}
                </details>
              )}
              {data.state !== "ready" && status(data) && (
                <p className="state">
                  {status(data)}
                  {data.last_job?.error_code === "unknown" &&
                    " В демонаборе нет такого примера."}
                </p>
              )}
              {card?.reasons?.length ? (
                <details open>
                  <summary>Почему найдено?</summary>
                  {card.reasons.map((r, j) => (
                    <div key={j}>{r}</div>
                  ))}
                </details>
              ) : null}
              {f.topics?.length ? (
                <p className="muted">{f.topics.join(" · ")}</p>
              ) : null}
              {f.summary && <p>{f.summary}</p>}
              {data.kind === "recipe" && (
                <>
                  {f.minutes != null && (
                    <button
                      className="link"
                      onClick={() =>
                        show(
                          manual("minutes")
                            ? undefined
                            : f.minutes_evidence_id || undefined,
                        )
                      }
                    >
                      {f.minutes} мин {manual("minutes") && "· Вручную"}
                      <ChevronRight />
                    </button>
                  )}
                  <h3>Состав</h3>
                  {f.composition !== "complete" && (
                    <button className="warn" onClick={() => show()}>
                      {f.composition === "partial"
                        ? "Часть состава не видна"
                        : "Полнота неизвестна"}{" "}
                      · Проверить источник
                    </button>
                  )}
                  {manual("ingredients") && (
                    <small>Состав исправлен вручную</small>
                  )}
                  {f.ingredients?.map((row, i) => (
                    <button
                      className="fact"
                      onClick={() => show(row.evidence_id)}
                      key={i}
                    >
                      <span>
                        {row.name}
                        <small>{roles[row.role]}</small>
                      </span>
                      <b>{row.amount_text}</b>
                      <ChevronRight />
                    </button>
                  ))}
                  <h3>Шаги</h3>
                  {f.steps?.length ? (
                    f.steps.map((step, i) => (
                      <button
                        key={i}
                        className="fact"
                        onClick={() => show(step.evidence_id)}
                      >
                        {i + 1}. {step.text}
                      </button>
                    ))
                  ) : (
                    <small>Шаги не указаны</small>
                  )}
                </>
              )}
              <div ref={source} className={focus ? "source proof" : "source"}>
                <h3>Источник</h3>
                {focus && (
                  <div className="state row">
                    <span>
                      {evidence ? (
                        <>
                          «{evidence.text}»
                          <small>
                            {evidence.source_id.startsWith("image")
                              ? "Сверьте с изображением"
                              : "Цитата из текста"}
                          </small>
                        </>
                      ) : (
                        "Проверьте оригинал"
                      )}
                    </span>
                    <button
                      aria-label="Скрыть подтверждение"
                      onClick={() => setFocus("")}
                    >
                      <X />
                    </button>
                  </div>
                )}
                {data.source_url && (
                  <a target="_blank" rel="noreferrer" href={data.source_url}>
                    {data.source_url} <ExternalLink size={16} />
                  </a>
                )}
                {data.origin_info?.media && (
                  <div className="sourceReport">
                    <strong>
                      {data.origin_info.media === "video"
                        ? "Видео сохранено"
                        : "Ссылка сохранена"}
                    </strong>
                    {data.origin_info.site && (
                      <span>{data.origin_info.site}</span>
                    )}
                    {data.origin_info.title && (
                      <span>{data.origin_info.title}</span>
                    )}
                    {data.origin_info.description && (
                      <span>Описание получено</span>
                    )}
                    {data.origin_info.article && (
                      <span>Текст страницы получен</span>
                    )}
                    {data.origin_info.subtitles && (
                      <span>Субтитры получены</span>
                    )}
                    {data.origin_info.media === "link" && (
                      <span>Видеофайл не загружен</span>
                    )}
                    {data.origin_info.frames && (
                      <span>
                        Кадров для разбора · {data.origin_info.frames}
                      </span>
                    )}
                    {data.origin_info.speech && (
                      <span>
                        {data.origin_info.speech === "recognized"
                          ? "Речь распознана на компьютере"
                          : data.origin_info.speech === "silent"
                            ? "Речь не обнаружена"
                            : "Распознавание речи недоступно"}
                      </span>
                    )}
                    {data.origin_info.issue && (
                      <span className="warn">{data.origin_info.issue}</span>
                    )}
                  </div>
                )}
                {data.raw_text && <p className="original">{data.raw_text}</p>}
                {data.origin_info?.speech === "recognized" && !readOnly && (
                  <details className="imports">
                    <summary>Исправить расшифровку</summary>
                    <textarea
                      defaultValue={data.raw_text || ""}
                      aria-label="Расшифровка"
                      onChange={(e) => setCaption(e.target.value)}
                    />
                    <button
                      className="plain"
                      disabled={busy || !caption.trim()}
                      onClick={() =>
                        change(
                          "/source",
                          json("POST", {
                            text: caption,
                            revision: data.revision,
                          }),
                        )
                      }
                    >
                      Сохранить текст
                    </button>
                  </details>
                )}
                {data.assets
                  .filter((a) => a.mime.startsWith("video/"))
                  .map((a) => (
                    <div key={a.id}>
                      <video
                        controls
                        poster={
                          data.cover_id
                            ? root + "/assets/" + data.cover_id
                            : undefined
                        }
                        preload="metadata"
                        playsInline
                        src={root + "/assets/" + a.id}
                      />
                      <small>
                        Разбор по отдельным кадрам.{" "}
                        {personal &&
                          !data.raw_text &&
                          "Речь можно распознать на этом компьютере."}
                      </small>
                    </div>
                  ))}
                {!readOnly && data.assets.some((a) => a.frame_time != null) && (
                  <>
                    <h3>Выбрать обложку</h3>
                    <div className="filmstrip">
                      {data.assets
                        .filter((a) => a.frame_time != null)
                        .map((a) => (
                          <button
                            key={a.id}
                            aria-pressed={a.id === data.cover_id}
                            disabled={busy}
                            onClick={() =>
                              void change(
                                "/cover",
                                json("PATCH", {
                                  asset: a.id,
                                  revision: data.revision,
                                }),
                              )
                            }
                          >
                            <img
                              src={root + "/assets/" + a.id + "?size=160"}
                              alt=""
                            />
                            {a.frame_time!.toFixed(1)} с
                          </button>
                        ))}
                    </div>
                  </>
                )}
                {data.assets
                  .filter((a) => a.mime.startsWith("image/"))
                  .map((a) => (
                    <a
                      target="_blank"
                      rel="noreferrer"
                      key={a.id}
                      href={root + "/assets/" + a.id}
                    >
                      {a.frame_time != null && (
                        <small>Кадр · {a.frame_time.toFixed(1)} с</small>
                      )}
                      <img
                        alt={"Открыть оригинал " + a.seq}
                        src={root + "/assets/" + a.id}
                      />
                    </a>
                  ))}
                {!readOnly &&
                  !data.raw_text &&
                  (data.source_url ||
                    data.assets.some((a) => a.mime.startsWith("video/"))) && (
                    <div className="imports">
                      {personal && data.source_url && (
                        <button
                          className="plain"
                          disabled={busy}
                          onClick={() => change("/source", json("POST", {}))}
                        >
                          {busy ? "Получаю…" : "Загрузить текст страницы"}
                        </button>
                      )}
                      <details>
                        <summary>Добавить описание или субтитры</summary>
                        {personal &&
                          data.assets.some((a) =>
                            a.mime.startsWith("video/"),
                          ) && (
                            <>
                              <button
                                className="plain"
                                disabled={busy || !!caption.trim()}
                                onClick={async () => {
                                  setBusy(true);
                                  setError("");
                                  try {
                                    const draft = await api<{ text: string }>(
                                      path + "/transcribe",
                                      json("POST", {}),
                                    );
                                    setCaption(draft.text);
                                  } catch (e) {
                                    setError((e as Error).message);
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                              >
                                {busy ? "Обработка…" : "Распознать речь"}
                              </button>
                              <small>
                                Проверьте текст перед добавлением. При
                                автоматическом разборе он будет передан в Codex.
                              </small>
                            </>
                          )}
                        <textarea
                          maxLength={50000}
                          aria-label="Описание"
                          readOnly={busy}
                          value={caption}
                          onChange={(e) => setCaption(e.target.value)}
                        />
                        <button
                          disabled={busy || !caption.trim()}
                          className="plain"
                          onClick={() =>
                            change("/source", json("POST", { text: caption }))
                          }
                        >
                          Добавить текст
                        </button>
                      </details>
                      {error && <p className="warn">{error}</p>}
                    </div>
                  )}
                {personal && !readOnly && data.state === "link_only" && (
                  <button
                    className="plain"
                    disabled={busy}
                    onClick={() => change("/retry", { method: "POST" })}
                  >
                    Повторить импорт ссылки
                  </button>
                )}
                {!readOnly && data.source_url && (
                  <label className="button plain">
                    <ImagePlus />
                    Добавить скриншот или видео
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp,video/mp4,video/webm"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file)
                          void change("/assets", {
                            method: "POST",
                            body: fileBody(file),
                          });
                      }}
                    />
                  </label>
                )}
              </div>
              {data.provider === "fixture" && data.state !== "link_only" && (
                <button
                  className="plain"
                  disabled={busy}
                  onClick={() =>
                    change("/retry?provider=fixture", { method: "POST" })
                  }
                >
                  <RefreshCw />
                  Повторить · демо
                </button>
              )}
              {data.can_codex &&
                !["running", "queued", "link_only"].includes(data.state) && (
                  <button
                    className="plain"
                    disabled={busy}
                    onClick={() =>
                      change("/retry?provider=local_codex", { method: "POST" })
                    }
                  >
                    <RefreshCw />
                    {data.provider === "local_codex"
                      ? "Повторить разбор"
                      : "Разобрать в облаке · GPT-6 Luna"}
                  </button>
                )}
              {!readOnly &&
                (confirm ? (
                  <div className="state">
                    <p>Удалить материал вместе с оригиналом и исправлениями?</p>
                    <div className="row">
                      <button onClick={() => setConfirm(false)}>Отмена</button>
                      <button
                        disabled={busy}
                        className="danger"
                        onClick={() => change("", { method: "DELETE" })}
                      >
                        Удалить
                      </button>
                    </div>
                  </div>
                ) : (
                  <button className="danger" onClick={() => setConfirm(true)}>
                    <Trash2 />
                    Удалить материал
                  </button>
                ))}
            </>
          )}
        </>
      )}
    </aside>
  );
}
