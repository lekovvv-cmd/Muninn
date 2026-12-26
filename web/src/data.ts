export const root = "/api/v1";
export const roles = {
  included: "В составе",
  excluded: "Исключён",
  optional: "По желанию",
  alternative: "Замена",
  uncertain: "Неясно",
};
export type Ingredient = {
  name: string;
  role: keyof typeof roles;
  amount_text: string | null;
  evidence_id?: string;
};
export type Origin = {
  title?: string;
  site?: string;
  media?: string;
  description?: boolean;
  article?: boolean;
  subtitles?: boolean;
  frames?: number;
  speech?: string;
  issue?: string;
};
export type Card = {
  preparing?: boolean;
  origin_info?: Origin;
  id: string;
  title: string;
  kind: string;
  provider: string;
  state: string;
  error_code?: string;
  revision: number;
  group_title: string;
  excerpt: string;
  cover: string | null;
  video?: boolean;
  site?: string;
  aspect?: number;
  minutes: number | null;
  composition: string;
  ingredients: Ingredient[] | null;
  x: number;
  y: number;
  group_id: string;
  pinned: boolean;
  version: number;
  bucket: string;
  reasons: string[];
  related: string[];
  manual_links: string[];
};
export type Group = {
  samples?: string[];
  pinned: boolean;
  version: number;
  parent_id?: string;
  main_count?: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  id: string;
  title: string;
  count: number;
  x: number;
  y: number;
};
export type List = {
  semantic_possible?: boolean;
  group_matches?: Record<string, number>;
  items: Card[];
  groups: Group[];
  filters: string[];
  total: number;
  next_cursor: number | null;
};
export type Full = Pick<
  Card,
  "id" | "title" | "kind" | "state" | "revision" | "provider"
> & {
  can_codex: boolean;
  cover_id?: string;
  origin_info?: Origin;
  preparing?: boolean;
  source_url: string | null;
  raw_text: string | null;
  fields: {
    summary?: string;
    minutes?: number | null;
    ingredients?: Ingredient[];
    topics?: string[];
    composition?: string;
    steps?: { text: string; evidence_id: string }[];
    minutes_evidence_id?: string;
    evidence?: { id: string; text: string; source_id: string }[];
  };
  assets: {
    id: string;
    seq: number;
    mime: string;
    preview_only?: boolean;
    cover_score?: number;
    frame_time: number | null;
  }[];
  placements: { title: string; group_id: string; is_primary: boolean }[];
  corrections: { field_path: string }[];
  last_job?: { error_code: string };
  analysis?: { provider: string; model: string };
};
export class Failure extends Error {
  constructor(
    message: string,
    public duplicate?: string,
  ) {
    super(message);
  }
}
export async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(root + url, init).catch(() => {
    throw new Failure("Нет связи с сервером. Повторите попытку.");
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Failure(
      typeof data.detail === "string"
        ? data.detail
        : data.detail?.message || "Не удалось выполнить действие",
      data.detail?.duplicate,
    );
  return data;
}
export function json(method: string, body: unknown) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}
export function fileBody(file: File) {
  const form = new FormData();
  form.append("file", file);
  return form;
}
export async function load(
  space: string,
  q: string,
  count = 100,
  signal?: AbortSignal,
  group = "",
  semantic = false,
  viewport = "",
) {
  const url =
    "/spaces/" +
    space +
    "/items?q=" +
    encodeURIComponent(q) +
    (q || group || viewport ? "&include_groups=false" : "") +
    "&semantic=" +
    semantic +
    (group ? "&group=" + group : "") +
    (viewport ? "&viewport=" + encodeURIComponent(viewport) : "");
  const size = Math.min(500, count);
  const data = await api<List>(url + "&limit=" + size, { signal });
  let cursor = data.next_cursor;
  while (cursor !== null && cursor < count) {
    const next = await api<List>(
      url + "&cursor=" + cursor + "&limit=" + Math.min(500, count - cursor),
      { signal },
    );
    data.items.push(...next.items);
    cursor = next.next_cursor;
  }
  data.next_cursor = cursor;
  return data;
}
export function status(
  c: Pick<Card, "state" | "provider"> & {
    preparing?: boolean;
    error_code?: string;
    last_job?: { error_code: string };
  },
) {
  if (c.preparing) return "Получаю содержимое…";
  switch (c.state) {
    case "manual":
      return "Ручной режим";
    case "link_only":
      return "Ссылка сохранена. Содержание ролика пока недоступно";
    case "running":
      return "Разбираю…";
    case "ready":
      return c.provider === "local_codex" ? "Готово" : "";
    case "queued":
      return "В очереди";
    case "paused":
      return "Квота исчерпана. Разбор на паузе";
    case "failed":
      return (
        (
          {
            invalid: "Некорректный ответ модели",
            timeout: "Модель не ответила вовремя",
            unavailable: "Нет связи с моделью",
          } as Record<string, string>
        )[c.error_code || c.last_job?.error_code || ""] ||
        "Не удалось разобрать материал. Оригинал на месте"
      );
    default:
      return "";
  }
}
export const buckets = ["Точные совпадения", "Состав неполный", "По желанию"];
