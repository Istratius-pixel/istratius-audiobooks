# -*- coding: utf-8 -*-
"""Надёжная параллельная загрузка файлов модели с HuggingFace (Range-чанки + sha256)."""
import hashlib
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from huggingface_hub import HfApi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONNS = 8
CHUNK = 16 * 1024 * 1024
UA = "Mozilla/5.0"

torch_lock = threading.Lock()
done_bytes = [0]
total_bytes = [0]
names = {}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(16 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def _headers(extra=None):
    h = {"User-Agent": UA}
    if extra:
        h.update(extra)
    return h


def download_small(url, dest, size):
    last = None
    for attempt in range(6):
        try:
            r = requests.get(url, headers=_headers(), timeout=120)
            r.raise_for_status()
            if len(r.content) != size:
                raise RuntimeError(f"size {len(r.content)} != {size}")
            tmp = dest + ".part"
            with open(tmp, "wb") as f:
                f.write(r.content)
            os.replace(tmp, dest)
            return
        except Exception as e:
            last = e
            time.sleep(1 + attempt * 2)
    raise RuntimeError(f"failed {url}: {last}")


def fetch_file(repo, path, size, sha, dest):
    url = f"https://huggingface.co/{repo}/resolve/main/{path}"
    if os.path.exists(dest) and os.path.getsize(dest) == size:
        if not sha or sha256_file(dest) == sha:
            print("skip (ok)", path, flush=True)
            with torch_lock:
                done_bytes[0] += size
            return
        print("size ok but sha mismatch -> redownload", path, flush=True)
        os.remove(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if size <= 8 * 1024 * 1024:
        download_small(url, dest, size)
        with torch_lock:
            done_bytes[0] += size
        print("ok", path, size, flush=True)
        return

    parts_dir = dest + ".parts"
    os.makedirs(parts_dir, exist_ok=True)
    ranges = []
    s, i = 0, 0
    while s < size:
        e = min(s + CHUNK - 1, size - 1)
        ranges.append((i, s, e))
        i += 1
        s = e + 1

    def get_part(idx, s, e):
        part = os.path.join(parts_dir, f"{idx:05d}.part")
        want = e - s + 1
        if os.path.exists(part) and os.path.getsize(part) == want:
            with torch_lock:
                done_bytes[0] += want
            return part
        last = None
        for attempt in range(8):
            try:
                r = requests.get(url, headers=_headers({"Range": f"bytes={s}-{e}"}),
                                 timeout=180, stream=True)
                if r.status_code not in (200, 206):
                    raise RuntimeError(f"http {r.status_code}")
                data = bytearray()
                for chunk in r.iter_content(1024 * 1024):
                    if chunk:
                        data.extend(chunk)
                if len(data) != want:
                    raise RuntimeError(f"short {len(data)} != {want}")
                tmp = part + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, part)
                with torch_lock:
                    done_bytes[0] += want
                return part
            except Exception as e:
                last = e
                time.sleep(1 + attempt * 1.5)
        raise RuntimeError(f"part {idx} failed: {last}")

    print(f"start {path}: {size/1e6:.0f} MB in {len(ranges)} chunks x {CONNS} conns", flush=True)
    with ThreadPoolExecutor(max_workers=CONNS) as ex:
        futs = [ex.submit(get_part, idx, s, e) for idx, s, e in ranges]
        for f in as_completed(futs):
            f.result()
    tmp = dest + ".merge"
    with open(tmp, "wb") as out:
        for idx in range(len(ranges)):
            with open(os.path.join(parts_dir, f"{idx:05d}.part"), "rb") as f:
                shutil.copyfileobj(f, out, 4 * 1024 * 1024)
    if sha:
        got = sha256_file(tmp)
        if got != sha:
            raise RuntimeError(f"sha mismatch for {path}: {got} != {sha}")
    os.replace(tmp, dest)
    shutil.rmtree(parts_dir, ignore_errors=True)
    print("done", path, flush=True)


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    models = [
        ("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-VoiceDesign")),
        ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-Base")),
        ("siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf", os.path.join(ROOT, "models", "Qwen3-TTS-12Hz-1.7B-RU-Stress-CF")),
    ]
    api = HfApi()
    for repo, local in models:
        short = repo.split("/")[-1]
        if only and only not in short:
            continue
        files = []
        for it in api.list_repo_tree(repo_id=repo, recursive=True):
            if not hasattr(it, "size") or it.size is None:
                continue
            if it.path.endswith(".md") or it.path == ".gitattributes":
                continue
            if it.path.split("/")[0] in ("eval", "meter", "scripts", "lora"):
                continue
            lfs = getattr(it, "lfs", None)
            sha = getattr(lfs, "sha256", None) if lfs else None
            files.append((it.path, int(it.size), sha))
        for _, sz, _ in files:
            total_bytes[0] += sz
        # сначала мелкие файлы, потом крупные
        files.sort(key=lambda x: x[1])
        def progress():
            while True:
                time.sleep(10)
                with torch_lock:
                    d, tt = done_bytes[0], max(total_bytes[0], 1)
                print(f"[progress] {d/1e9:.2f}/{tt/1e9:.2f} GB ({d/tt*100:.0f}%)", flush=True)
        threading.Thread(target=progress, daemon=True).start()
        for path, size, sha in files:
            fetch_file(repo, path, size, sha, os.path.join(local, path))
    print("ALL_DONE", flush=True)


if __name__ == "__main__":
    main()
