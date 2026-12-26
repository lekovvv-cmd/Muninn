import { useState } from "react";
import { FilePlus2, ArrowRight, X, Images } from "lucide-react";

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
  enqueue: (input: Input) => void;
  demo: () => void;
};
export function Capture({
  automatic,
  initial,
  space,
  onClose,
  enqueue,
  demo,
}: Props) {
  const [value, setValue] = useState(initial.text || ""),
    [files, setFiles] = useState(initial.files || []);
  const file = files[0];
  function pick(list: FileList) {
    if (!list.length) return;
    const batch = Array.from(list);
    if (space === "shared") setFiles(batch);
    else {
      enqueue({ ...initial, files: batch });
      onClose?.();
    }
  }
  function send() {
    enqueue({ ...initial, files, text: value });
    onClose?.();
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
          <button
            onClick={() => setFiles(files.slice(1))}
            aria-label="Убрать файл"
          >
            <X />
          </button>
        </p>
      ) : (
        <textarea
          autoFocus={!!onClose}
          value={value}
          placeholder="Вставь ссылку или текст"
          onChange={(e) => {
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

            onChange={(e) => {
              if (e.target.files) pick(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        <button
          className="primary"
          disabled={!file && !value.trim()}
          onClick={() => send()}
        >
          {space === "shared" ? "Сохранить на общей доске" : "Сохранить"}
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
      {!onClose && space === "personal" && (
        <button className="link" onClick={demo}>
          <Images />
          Открыть демоколлекцию
        </button>
      )}
    </section>
  );
}
