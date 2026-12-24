"""Локальный CPU-индекс. Отсутствие модели не блокирует запись и полнотекстовый поиск."""

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Lock, Thread

engine = None
status = {"state": "cold", "loads": 0}
_stop = Event()
_lock = Lock()
_child = None
_kind = None
_last = 0.0


def release():
    global _child, _kind
    if _child:
        _child.terminate()
        try:
            _child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _child.kill()
            _child.wait()
        _child.stdin.close()
        _child.stdout.close()
        _child = None
        if _kind == "search":
            status["state"] = "cold"
        _kind = None


def stop():
    _stop.set()
    with _lock:
        release()


def expire():
    while not _stop.wait(10):
        with _lock:
            if time.monotonic() - _last > (180 if _kind == "search" else 45):
                release()


def infer(kind, value):
    global _child, _kind, _last
    with _lock:
        fresh = not _child or _kind != kind or _child.poll() is not None
        if fresh:
            release()
            if kind == "search":
                status.update(state="loading", loads=status["loads"] + 1)
            _child = subprocess.Popen(
                [sys.executable, "-u", str(Path(__file__).resolve()), kind],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={
                    "HOME": "/tmp",
                    "HF_HUB_OFFLINE": "1",
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "TOKENIZERS_PARALLELISM": "false",
                },
            )
            _kind = kind
        try:
            _child.stdin.write((json.dumps(value) + "\n").encode())
            _child.stdin.flush()
            if not select.select(
                [_child.stdout], [], [], 150 if kind == "speech" else 75
            )[0]:
                raise TimeoutError
            result = json.loads(_child.stdout.readline())
            if kind == "search":
                status.update(state="ready", load_ms=result["load_ms"])
            return result["value"]
        except (ValueError, OSError, KeyError):
            release()
            raise
        finally:
            _last = time.monotonic()


def start():
    global engine
    _stop.clear()
    if (
        os.getenv("MUNINN_SEMANTIC", "1") == "1"
        and Path("/weights/model_quantized.onnx").is_file()
    ):
        engine = lambda text: infer("search", text)
    else:
        status["state"] = "offline"
    Thread(target=expire, daemon=True).start()


def load():
    global engine
    start = time.monotonic()
    try:
        path = Path("/weights/model_quantized.onnx")
        if not path.is_file():
            raise FileNotFoundError
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        tok = Tokenizer.from_file("/weights/tokenizer.json")
        tok.enable_truncation(128)
        opts = ort.SessionOptions()
        # Small personal collection, single input per run. Avoid a second packed
        # copy of the weights and a persistent arena sized for the largest query.
        opts.enable_cpu_mem_arena = False
        opts.add_session_config_entry("session.disable_prepacking", "1")
        opts.intra_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        session = ort.InferenceSession(
            str(path), opts, providers=["CPUExecutionProvider"]
        )
        names = [x.name for x in session.get_inputs()]

        def encode(text):
            ids = tok.encode(text[:4000])
            data = {
                "input_ids": ids.ids,
                "attention_mask": ids.attention_mask,
                "token_type_ids": ids.type_ids,
            }
            feed = {k: np.array([data[k]], dtype=np.int64) for k in names}
            out = session.run(None, feed)[0][0]
            v = out.mean(axis=0)
            return (v / np.linalg.norm(v)).tolist()

        assert len(encode("Проверка")) == 384
        engine = encode
        status["state"] = "ready"
    except Exception:  # noqa: BLE001 — отказ необязательной локальной модели
        status["state"] = "offline"
    finally:
        status["load_ms"] = round((time.monotonic() - start) * 1000, 1)


def vector(text):
    if engine and text:
        try:
            return engine(text)
        except Exception:  # noqa: BLE001 — отказ необязательной локальной модели
            status["state"] = "offline"
    return None


# Only vectors and version identifiers are cached. PostgreSQL remains authoritative.
_snapshot = None


def rank(db, s, text):
    query = vector(text)
    if not query:
        return {}
    import numpy as np

    fill(db, s)
    return score(db, s, query, np)


def fill(db, s):
    missing = db.execute(
        """SELECT id,revision,title,fields->>'summary' AS summary,
        left(coalesce(raw_text,fields->'evidence'->0->>'text'),1500) body
        FROM items WHERE space_id=%s AND state IN ('ready','manual') AND embedding IS NULL
        ORDER BY created_at DESC LIMIT 12 FOR UPDATE SKIP LOCKED""",
        (s,),
    ).fetchall()
    for row in missing:
        v = vector(" ".join(filter(None, [row["title"], row["summary"], row["body"]])))
        if v:
            db.execute("UPDATE items SET embedding=%s WHERE id=%s", (v, row["id"]))
    return len(missing) == 12 and status["state"] == "ready"


def score(db, s, query, np):
    global _snapshot
    condition = "FROM items WHERE space_id=%s AND state IN ('ready','manual') AND embedding IS NOT NULL ORDER BY id"
    # Compare exact ordered pairs in binary form without materialising all
    # UUIDs as Python objects on every keystroke.
    stamp = db.execute(
        "SELECT array_send(array_agg(id ORDER BY id)) ids, array_send(array_agg(revision ORDER BY id)) revisions "
        + condition.removesuffix(" ORDER BY id"),
        (s,),
        binary=True,
    ).fetchone()
    if not stamp["ids"]:
        _snapshot = None
        return {}
    old = _snapshot
    if old is not None and old[0] == s and old[1] == stamp:
        keys, matrix = old[2:]
    else:
        rows = db.execute(
            "SELECT id,revision,array_send(embedding) AS raw " + condition,
            (s,),
            binary=True,
        ).fetchall()
        if not rows:
            return {}
        keys = [(r["id"], r["revision"]) for r in rows]
        # PostgreSQL 1D real[] uses a 20-byte header and (length, float4) per value.
        matrix = np.stack(
            [np.frombuffer(r["raw"], dtype=">f4", offset=20)[1::2] for r in rows]
        ).astype(np.float32)
        _snapshot = (s, stamp, keys, matrix)
    values = np.einsum("ij,j->i", matrix, np.asarray(query, dtype=np.float32))
    return {key[0]: float(value) for key, value in zip(keys, values)}


if __name__ == "__main__":
    if sys.argv[1] == "search":
        load()
        if not engine:
            sys.exit(2)
    else:
        from speech import transcribe

        def engine(path):
            return transcribe(Path(path).read_bytes())

    for line in sys.stdin:
        print(
            json.dumps(
                {"value": engine(json.loads(line)), "load_ms": status.get("load_ms")}
            )
        )
