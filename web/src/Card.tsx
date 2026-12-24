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
  return c.cover ? (
    <img
      className="cover"
      loading="lazy"
      src={root + "/assets/" + c.cover + "?size=" + (small ? 160 : 512)}
      alt=""
    />
  ) : (
    <div className={"cover " + tag}>
      <Icon size={22} />
      <div>{c.excerpt || c.title}</div>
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
                ? status(c)
                : ingredients || c.group_title}
            </div>
          </>
        )}
      </div>
    </>
  );
}
