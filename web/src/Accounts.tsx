import { useEffect, useState } from "react";
import { Copy, X, Users, Trash2, Bird } from "lucide-react";
import { api, json, fileBody, Failure } from "./data";
import type { Input } from "./Capture";
export type Session = {
  role: "owner" | "phone" | "editor" | "viewer" | "unpaired";
  id: string;
  name: string;
  space_id: string;
  guest: string;
  automatic?: boolean;
};
export async function bindDevice(session: Session) {
  if (!("caches" in window)) return;
  const cache = await caches.open("muninn-inbox");
  if (session.role === "phone" || session.role === "owner")
    await cache.put(
      "/device",
      new Response(
        JSON.stringify({
          id: session.id,
          role: session.role,
          automatic: session.automatic,
        }),
      ),
    );
  else await cache.delete("/device");
}
export async function receive(
  session: Session,
  onSaved: (id: string) => void,
): Promise<Input | null> {
  if (!("caches" in window) || !["phone", "owner"].includes(session.role))
    return null;
  const cache = await caches.open("muninn-inbox");
  for (const key of await cache.keys()) {
    const path = new URL(key.url).pathname;
    if (!path.startsWith("/draft/")) continue;
    const res = await cache.match(key);
    if (!res || +(res.headers.get("X-Expires") || 0) < Date.now()) {
      await cache.delete(key);
      continue;
    }
    if (res.headers.get("X-Device") !== session.id) continue;
    const form = await res.formData();
    const files = form
      .getAll("files")
      .filter((f) => f instanceof File && f.size) as File[];
    const text = String(
      form.get("url") || form.get("text") || form.get("title") || "",
    ).trim();
    const input = {
      ...(files.length ? { files } : { text }),
      draft: path,
      device: session.id,
    };
    if (!session.automatic || res.headers.get("X-Auto") !== "1") return input;
    let last = "";
    try {
      for (let i = 0; i < Math.max(files.length, 1); i++) {
        const file = files[i];
        const url = text.match(/https?:\/\/[^\s]+/i)?.[0];
        const saved = await api<{ id: string }>(
          "/spaces/personal/items?provider=auto",
          {
            method: "POST",
            headers: {
              "Idempotency-Key": path + "-" + i,
              "X-Muninn-Device": session.id,
              ...(file ? {} : { "Content-Type": "application/json" }),
            },
            body: file
              ? fileBody(file)
              : JSON.stringify(url ? { url } : { text }),
          },
        );
        last = saved.id;
      }
    } catch (e) {
      if (e instanceof Failure && e.duplicate) {
        onSaved(e.duplicate);
        return input;
      }
      throw new Error("Черновик на устройстве. " + (e as Error).message);
    }
    await cache.delete(key);
    if (location.search.includes("draft=")) history.replaceState(null, "", "/");
    onSaved(last);
  }
  return null;
}

export function SignIn({ error }: { error: string }) {
  const [code, setCode] = useState(""),
    [message, show] = useState(error);
  return (
    <main className="center">
      <form
        className="capture"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await api(
              "/join",
              json("POST", { code: code.split("#join=")[1] || code.trim() }),
            );
            location.reload();
          } catch (err) {
            show((err as Error).message);
          }
        }}
      >
        <div className="brand">
          <Bird />
          <b>Muninn</b>
        </div>
        <h2>Подключить устройство</h2>
        <p>
          Получите одноразовую ссылку у владельца коллекции. Она действует 15
          минут.
        </p>
        <input
          aria-label="Приглашение"
          type="password"
          autoComplete="off"
          value={code}
          placeholder="Ссылка или код"
          onChange={(e) => setCode(e.target.value)}
        />
        {message && <p role="alert">{message}</p>}
        <button type="submit" className="primary" disabled={!code}>
          Подключиться
        </button>
      </form>
    </main>
  );
}
const names = {
  viewer: "Только просмотр",
  editor: "Редактирование",
  phone: "Личное устройство",
};
type Device = {
  id: string;
  name: string;
  role: keyof typeof names;
  paired?: string;
};
export function Sharing({ session }: { session: Session }) {
  const [open, setOpen] = useState(false),
    [name, setName] = useState(""),
    [role, setRole] = useState<keyof typeof names>("viewer");
  const [url, setUrl] = useState(""),
    [devices, setDevices] = useState<Device[]>([]),
    [message, show] = useState("");
  const reload = () =>
    api<Device[]>("/invites")
      .then(setDevices)
      .catch((e) => show(e.message));
  useEffect(() => {
    if (open) void reload();
  }, [open]);
  function close() {
    setOpen(false);
    setUrl("");
    show("");
  }
  if (session.role !== "owner")
    return <small className="guestName">{session.name}</small>;
  return (
    <>
      <button
        className="link share"
        title="Устройства и доступ"
        aria-label="Устройства и доступ"
        onClick={() => setOpen(true)}
      >
        <Users size={20} />
      </button>
      {open && (
        <div
          className="overlay"
          onClick={(e) => {
            if (e.currentTarget === e.target) close();
          }}
        >
          <form
            className="capture"
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                const result = await api<{ code: string }>(
                  "/invites",
                  json("POST", { name, role }),
                );
                setUrl(session.guest + "/#join=" + result.code);
                setName("");
                show("");
                await reload();
              } catch (err) {
                show((err as Error).message);
              }
            }}
          >
            <div className="row">
              <h2>Устройства и доступ</h2>
              <button type="button" aria-label="Закрыть" onClick={close}>
                <X />
              </button>
            </div>
            <label className="autoSetting">
              <input
                type="checkbox"
                checked={!!session.automatic}
                onChange={async (e) => {
                  const automatic = e.currentTarget.checked;
                  try {
                    await api("/preferences", json("PUT", { automatic }));
                    location.reload();
                  } catch (err) {
                    show((err as Error).message);
                  }
                }}
              />{" "}
              Автоматический разбор личных материалов
              <small>
                Текст открытых страниц, снимки, кадры и распознанная речь
                передаются в Codex. При выключении сохраняются только оригиналы,
                очередь ставится на паузу.
              </small>
            </label>
            <label>
              Имя или устройство
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={42}
                placeholder="Например, планшет"
              />
            </label>
            <label>
              Права
              <select
                value={role}
                onChange={(e) => {
                  setRole(e.target.value as Device["role"]);
                  setUrl("");
                }}
              >
                {Object.entries(names).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <p className="muted">
              {role === "phone"
                ? "Полный доступ к личным материалам, включая удаление и разбор в облаке. Только для своего устройства."
                : "Откроется только общая доска. Личная коллекция останется закрытой."}
            </p>
            <button className="primary" disabled={!name.trim()}>
              Создать приглашение
            </button>
            {url && (
              <>
                <small>Одноразовая ссылка действует 15 минут</small>
                <div className="row">
                  <input
                    aria-label="Одноразовая ссылка"
                    value={url}
                    readOnly
                    onFocus={(e) => e.target.select()}
                  />
                  <button
                    type="button"
                    aria-label="Копировать"
                    onClick={() =>
                      navigator.clipboard
                        .writeText(url)
                        .then(() => show("Скопировано"))
                        .catch(() => show("Выделите ссылку для копирования"))
                    }
                  >
                    <Copy />
                  </button>
                </div>
              </>
            )}
            {!session.guest.startsWith("https:") && (
              <small>
                Сейчас ссылка открывается только на этом компьютере. Для
                телефона нужен защищённый адрес входа.
              </small>
            )}
            {message && <p>{message}</p>}
            {devices.map((d) => (
              <div key={d.id} className="row">
                <div>
                  <strong>{d.name}</strong>
                  <p className="muted">
                    {names[d.role]} · {d.paired ? "Подключено" : "Ожидает"}
                  </p>
                </div>
                <button
                  type="button"
                  aria-label={"Отозвать " + d.name}
                  onClick={async () => {
                    try {
                      await api("/invites/" + d.id, { method: "DELETE" });
                      setUrl("");
                      await reload();
                    } catch (err) {
                      show((err as Error).message);
                    }
                  }}
                >
                  <Trash2 />
                </button>
              </div>
            ))}
          </form>
        </div>
      )}
    </>
  );
}
