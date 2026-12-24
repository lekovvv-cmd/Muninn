import { useRef, useState } from "react";
import { FilePlus2, ArrowRight, X, Images } from "lucide-react";
import { api, fileBody, Failure, type Card } from "./data";
export type Input = {
  draft?: string;
  device?: string;
  files?: File[];
  text?: string;
};
type Props = {
  initial: Input;
  automatic?: boolean;
  space: string;
  onClose?: () => void;
  shown: (id: string, open: boolean) => void;
  demo: () => void;
};
export function Capture({
  automatic,
  initial,
  space,
  onClose,
  shown,
  demo,
}: Props) {
  const [value, setValue] = useState(initial.text || ""),
    [files, setFiles] = useState(initial.files || []);
  const file = files[0];
  const [error, setError] = useState(""),
    [duplicate, setDuplicate] = useState(""),
    [busy, setBusy] = useState(false);
  const key = useRef<string>(
    initial.draft ? initial.draft + "-0" : crypto.randomUUID(),
  );
  const remaining = useRef<File[]>([]);
  function reset() {
    remaining.current = [];
    key.current = crypto.randomUUID();
    setError("");
    setDuplicate("");
  }
  function skip() {
    const next = files.slice(1);
    reset();
    setFiles(next);
    if (next.length) void send(next);
  }
  function pick(list: FileList) {
    if (!list.length || busy) return;
    const batch = Array.from(list);
    reset();
    setFiles(batch);
    void send(batch);
  }
  async function send(batch = files, again = false) {
    if (busy) return;
    setBusy(true);
    setError("");
    let f = batch[0];
    remaining.current = batch.slice(1);
    const text = value.trim(),
      provider = space === "demo" ? "fixture" : "auto";
    try {
      while (true) {
        const r = await api<Card>(
          "/spaces/" +
            space +
            "/items?provider=" +
            provider +
            "&duplicate=" +
            again,
          {
            method: "POST",
            headers: {
              "Idempotency-Key": key.current,
              ...(initial.device ? { "X-Muninn-Device": initial.device } : {}),
              ...(!f ? { "Content-Type": "application/json" } : {}),
            },
            body: f
              ? fileBody(f)
              : JSON.stringify(
                  /^https?:\/\/\S+$/i.test(text)
                    ? { url: text }
                    : { text: value },
                ),
          },
        );
        if (!remaining.current.length) {
          if (initial.draft) {
            await (await caches.open("muninn-inbox")).delete(initial.draft);
            history.replaceState(null, "", "/");
          }
          shown(r.id, false);
          break;
        }
        again = false;
        key.current = initial.draft
          ? initial.draft + "-" + (batch.length - remaining.current.length)
          : crypto.randomUUID();
        setFiles([...remaining.current]);
        f = remaining.current.shift()!;
        setDuplicate("");
      }
    } catch (e) {
      if (e instanceof Failure && e.duplicate) setDuplicate(e.duplicate);
      else setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section
      className="capture"
      data-capture
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        pick(e.dataTransfer.files);
      }}
    >
      <div className="row">
        <h2>
          {onClose
            ? "Добавить материал"
            : "Сохрани первую ссылку, заметку или картинку"}
        </h2>
        {onClose && (
          <button aria-label="Закрыть" onClick={onClose}>
            <X />
          </button>
        )}
      </div>
      {file ? (
        <p className="row">
          {files.length > 1
            ? files.length + " файлов · " + file.name
            : file.name}
          <button disabled={busy} onClick={skip} aria-label="Убрать файл">
            <X />
          </button>
        </p>
      ) : (
        <textarea
          disabled={busy}
          autoFocus={!!onClose}
          value={value}
          placeholder="Вставь ссылку или текст"
          onChange={(e) => {
            reset();
            setValue(e.target.value);
          }}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && value.trim())
              void send();
          }}
        />
      )}
      <div className="row wrap">
        <label className="button plain">
          <FilePlus2 />
          Добавить файл
          <input
            type="file"
            multiple
            accept="image/png,image/jpeg,image/webp,video/mp4,video/webm"
            disabled={busy}
            onChange={(e) => {
              if (e.target.files) pick(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        <button
          className="primary"
          disabled={busy || (!file && !value.trim())}
          onClick={() => send()}
        >
          {busy ? "Сохраняю…" : error ? "Повторить" : "Сохранить"}
          <ArrowRight />
        </button>
      </div>
      <p className="muted">
        Вставь через Ctrl+V или перетащи файлы. Снимки до 15 МиБ, MP4 и WebM до
        64 МиБ и 3 минут.
      </p>
      {automatic && (
        <p className="muted">
          Тексты, снимки, доступное содержимое ссылок, кадры и речь разберёт
          GPT-6 Luna через вашу облачную сессию ChatGPT. В запрос попадут также
          названия групп и примеры заголовков.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {duplicate && (
        <>
          <p>Этот файл уже сохранён.</p>
          <div className="row wrap">
            {files.length > 1 ? (
              <button className="plain" onClick={skip}>
                Пропустить и продолжить
              </button>
            ) : (
              <button className="plain" onClick={() => shown(duplicate, true)}>
                Открыть сохранённое
              </button>
            )}
            <button className="primary" onClick={() => send(files, true)}>
              Сохранить ещё раз
            </button>
          </div>
        </>
      )}
      {!onClose && space === "personal" && (
        <button className="link" onClick={demo}>
          <Images />
          Открыть демоколлекцию
        </button>
      )}
    </section>
  );
}
