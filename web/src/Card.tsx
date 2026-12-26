import { useState } from "react";
import {
  Clock3,
  Terminal,
  PenTool,
  NotebookText,
  Link2,
  Utensils,
  Pin,
} from "lucide-react";
import { root, status, type Card } from "./data";
export function Preview({ c, small = false }: { c: Card; small?: boolean }) {
  const tag =
    c.kind === "recipe"
      ? "food"
      : c.group_title === "DevOps"
        ? "ops"
        : c.group_title === "Дизайн"
          ? "design"
          : "note";
  const Icon =
    c.state === "link_only"
      ? Link2
      : tag === "food"
        ? Utensils
        : tag === "ops"
          ? Terminal
          : tag === "design"
            ? PenTool
            : NotebookText;
  const [loaded, show] = useState(""),
    [failed, fail] = useState("");
  const src = root + "/assets/" + c.cover + "?size=" + (small ? 160 : 512);
  const detail = c.excerpt?.trim().startsWith(c.title)
    ? c.excerpt.trim().slice(c.title.length).trim()
    : c.excerpt;
  if (c.cover && failed !== src)
    return (
      <div className={"art" + (loaded === src ? " loaded" : "")}>
        {loaded !== src && <small>Загрузка…</small>}
        <img
          key={src}
          className={
            "cover" +
            (c.aspect && c.aspect < 0.55 && !c.video ? " document" : "")
          }
          loading="lazy"
          src={src}
          alt=""
          onLoad={() => show(src)}
          onError={() => fail(src)}
        />
      </div>
    );
  return (
    <div className={"cover " + tag}>
      <Icon size={22} />
      <div>
        {failed === src
          ? "Ошибка обложки"
          : detail || (c.video || c.site ? "Без обложки" : "Заметка")}
      </div>
    </div>
  );
}
export function Tile({ c, small = false }: { c: Card; small?: boolean }) {
  const ingredients = c.ingredients
    ?.filter((i) => i.role === "included")
    .slice(0, 3)
    .map((i) => i.name)
    .join(", ");
  return (
    <>
      <Preview c={c} small={small} />
      <div className="caption">
        <strong>
          {c.pinned && <Pin size={14} />} {c.title}
        </strong>
        {!small && (
          <>
            <div className="metadata">
              {c.minutes != null && (
                <>
                  <Clock3 size={15} />
                  {c.minutes} мин
                </>
              )}
              {c.composition === "partial" && (
                <span className="warn">Состав неполный</span>
              )}
            </div>
            <div className="line">
              {["queued", "running", "failed", "paused", "link_only"].includes(
                c.state,
              )
                ? c.state === "link_only" && c.site
                  ? c.site.replace(/^www\./, "") + " · Ссылка сохранена"
                  : status(c)
                : [
                    c.site?.replace(/^www\./, "") || (c.video ? "Видео" : ""),
                    ingredients || c.group_title,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </div>
          </>
        )}
      </div>
    </>
  );
}
