"""Один процесс app-server, отдельный изолированный поток на каждый материал."""

import argparse
import json
import os
import threading
import time
from pathlib import Path

import httpx
from luna import Luna, ProviderError, clock, elapsed


def post(client, path, **body):
    return client.post(path, json=body).raise_for_status().json()


def log(**fields):
    print(json.dumps(fields), flush=True)


def process(client, provider, job, start):
    lease = job["lease_id"]
    stats = {"claim_http_ms": elapsed(start), "calls": 0}
    cancel = threading.Event()

    def renew():
        while not cancel.wait(6):
            try:
                post(client, "renew", lease_id=lease)
                post(client, "beat", status="ready")
            except httpx.HTTPError:
                cancel.set()

    watch = threading.Thread(target=renew, daemon=True)
    watch.start()
    try:
        if job["cached"]:
            data = job["cached"]
        else:
            result = provider.analyze(job, cancel, stats)
            data = {
                "result": result.extraction.model_dump(),
                "organization": result.organization.model_dump(),
            }
    except ProviderError as error:
        code = str(error)
        data = {
            "error": code if code in ("quota", "timeout", "invalid") else "unavailable"
        }
    except ValueError:
        data = {"error": "invalid"}
    except (OSError, KeyError, TypeError):
        data = {"error": "unavailable"}
    finally:
        cancel.set()
        watch.join(1)
    t = clock()
    response = post(client, "finish", lease_id=lease, metrics=stats, **data)
    log(
        trace=job["trace"],
        state=response["state"],
        finish_http_ms=elapsed(t),
        worker_ms=elapsed(start),
        **stats,
    )
    return data.get("error")


def serve(client, stop):
    backend = None
    next_beat = 0
    try:
        while not stop.exists():
            try:
                if backend is None:
                    backend = Luna()
                    log(**backend.startup)
                    next_beat = 0
                if backend.proc.poll() is not None:
                    raise ProviderError("unavailable")
                if clock() >= next_beat:
                    post(client, "beat", status="ready")
                    next_beat = clock() + 8
                t = clock()
                job = post(client, "claim")
                if not job:
                    time.sleep(0.55)
                    continue
                issue = process(client, backend, job, t)
                if issue and issue != "invalid":
                    raise ProviderError(issue)
            except (
                ProviderError,
                OSError,
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
            ) as err:
                code = str(err) if isinstance(err, ProviderError) else "unavailable"
                log(status=code)
                if backend:
                    backend.close()
                    backend = None
                try:
                    post(client, "beat", status=code)
                except httpx.HTTPError:
                    pass
                for _ in range(8 if code == "quota" else 16):
                    if stop.exists():
                        break
                    time.sleep(0.5)
    finally:
        if backend:
            backend.close()
        try:
            post(client, "beat", status="offline")
        except httpx.HTTPError:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["serve", "smoke"])
    args = parser.parse_args()
    if args.command == "smoke":
        provider = Luna()
        stats = {}
        try:
            result = provider.analyze(
                {
                    "sources": {"text-1": "Сады города. Весной высадили пять лип."},
                    "images": [],
                    "groups": [],
                },
                threading.Event(),
                stats,
            )
            log(kind=result.extraction.kind, **provider.startup, **stats)
        finally:
            provider.close()
        return
    port = int(os.environ.get("MUNINN_PORT", "8080"))
    directory = Path(os.environ["LOCALAPPDATA"]) / "Muninn"
    import msvcrt

    with (directory / f"{port}.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/worker/",
            headers={"Authorization": "Bearer " + os.environ["WORKER_SECRET"]},
            trust_env=False,
            timeout=25,
        ) as client:
            serve(client, directory / f"{port}.stop")


if __name__ == "__main__":
    main()
