"""Asynchronous media jobs for the authenticated Colab worker."""

import re
from pathlib import Path
import tempfile
import threading
import time

import requests

from .config import DATA_DIR, gpu_endpoint, interaction_settings
from .private_text import mask_secrets
from .providers.direct import probe_gpu_endpoint, gpu_failure

MAX_BYTES = 200 * 1024 * 1024
_jobs = {}
_lock = threading.Lock()


def recent_jobs():
    with _lock:
        return [dict(j) for j in reversed(list(_jobs.values()))][:20]


def merged_jobs():
    from .video_build import recent_jobs as video_jobs

    return recent_jobs() + video_jobs()


def _video_info(path):
    """Check the file independently of the worker's success response."""
    try:
        import av

        with av.open(str(path), format="mp4", options={"protocol_whitelist": "file"}) as clip:
            stream = clip.streams.video[0]
            if not (0 < stream.width <= 8192 and 0 < stream.height <= 8192):
                raise ValueError("Invalid dimensions")
            duration = float(stream.duration * stream.time_base) if stream.duration else 0
            if duration <= 0 or next(clip.decode(stream), None) is None:
                raise ValueError("Missing video")
            return dict(duration_seconds=duration, width=stream.width, height=stream.height)
    except ImportError as exc:
        raise ValueError("Install PyAV to verify video downloads.") from exc
    except Exception as exc:
        raise ValueError("Unreadable video stream or duration.") from exc


def _download(response, filename, *, metadata=None):
    if not re.fullmatch(r"[a-f0-9]{32}\.mp4", filename):
        raise ValueError("Unsafe filename")
    if int(response.headers.get("Content-Length", 0)) > MAX_BYTES:
        raise ValueError("File too large")
    folder = DATA_DIR / "artifacts"
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve().parent != DATA_DIR.resolve():
        raise ValueError("Unsafe folder")
    target = folder / filename
    total = 0
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as fp:
        tmp = Path(fp.name)
        try:
            for chunk in response.iter_content(65536):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ValueError("File too large")
                fp.write(chunk)
            fp.close()
            if not total or (
                response.headers.get("Content-Length")
                and total != int(response.headers["Content-Length"])
            ):
                raise ValueError("Incomplete file")
            with tmp.open("rb") as src:
                if src.read(8)[4:] != b"ftyp":
                    raise ValueError("Invalid MP4")
            info = _video_info(tmp)
            tmp.replace(target)
            if metadata is not None:
                metadata.update(info)
            return str(target)
        finally:
            fp.close()
            tmp.unlink(missing_ok=True)


def _request(ep, method, suffix="", **kwargs):
    if interaction_settings().get("local_only") or gpu_endpoint("gpu_worker") != ep:
        raise ValueError("Worker disconnected")
    url = ep["base_url"].rstrip("/").removesuffix("/v1") + "/media/jobs" + suffix
    try:
        r = requests.request(
            method,
            url,
            headers={"Authorization": "Bearer " + ep["api_key"]},
            timeout=(10, 180),
            allow_redirects=False,
            **kwargs,
        )
    except requests.Timeout:
        gpu_failure("gpu_worker")
        raise
    if r.status_code == 404 or r.status_code >= 500:
        gpu_failure("gpu_worker")
    if r.status_code not in (200, 202):
        r.close()
        raise ValueError("Worker request failed")
    return r


def _poll(ep, jid):
    from .providers import outcomes
    from .providers.router import _model_label
    start = time.monotonic()
    def update(**fields):
        with _lock:
            _jobs[jid].update(fields)
            if fields.get("status") in ("completed","failed"):
                done = fields["status"] == "completed"
                elapsed = round((time.monotonic()-start)*1000)
                outcomes.record("media","gpu_worker",_model_label(ep.get("model")),
                                "answered" if done else "failed",elapsed,
                                elapsed if done else None,verified=done)

    try:
        deadline = time.monotonic() + 3600
        while time.monotonic() < deadline:
            with _request(ep, "GET", "/" + jid) as response:
                info = response.json()
            status = info.get("status")
            if info.get("job_id", jid) != jid:
                raise ValueError("Job mismatch")
            if status == "completed":
                info = {}
                with _request(ep, "GET", "/" + jid + "/file", stream=True) as response:
                    path = _download(response, jid + ".mp4", metadata=info)
                update(status="completed", path=path, progress=1, **info)
                return
            if status not in ("running", "queued"):
                raise ValueError("Render failed")
            update(status=status, progress=float(info.get("progress") or 0))
            time.sleep(3)
    except Exception:
        update(status="failed", error="Check the worker, render log and output file.")
        return
    update(status="failed", error="Media polling timed out.")


def submit_job(kind, prompt="", **inputs):
    from .config import load_settings
    if interaction_settings().get("local_only") or load_settings().get("zeno_mode") in ("instant","local"):
        raise ValueError("Choose Power for cloud media jobs.")
    if kind not in ("t2v", "i2v", "lipsync"):
        raise ValueError("Unsupported media job")
    required = {
        "t2v": (),
        "i2v": ("image_b64",),
        "lipsync": ("video_b64", "audio_b64"),
    }[kind]
    if set(inputs) != set(required) or any(
        not v or len(v) > 28_000_000 for v in inputs.values()
    ):
        raise ValueError("Check the required media inputs")
    if kind != "lipsync" and not prompt.strip():
        raise ValueError("A prompt is required")
    ep = gpu_endpoint("gpu_worker")
    h = probe_gpu_endpoint("gpu_worker")
    if (
        not h.get("ok")
        or h.get("mode") != "media"
        or (h.get("capabilities") and kind not in h["capabilities"])
    ):
        raise ValueError("Start the Colab media worker and check its connection.")
    with _request(
        ep, "POST", json=dict(kind=kind, prompt=mask_secrets(prompt), **inputs)
    ) as response:
        jid = response.json().get("job_id")
    if not isinstance(jid, str) or not re.fullmatch(r"[a-f0-9]{32}", jid):
        raise ValueError("Invalid job ID")
    with _lock:
        if jid in _jobs:
            return dict(_jobs[jid])
        for old in list(_jobs):
            if len(_jobs) < 100:
                break
            if _jobs[old]["status"] in ("failed", "completed"):
                del _jobs[old]
        job = dict(
            id=jid,
            job_id=jid,
            kind=kind,
            status="queued",
            progress=0,
            created_at=time.time(),
        )
        _jobs[jid] = dict(job)
    threading.Thread(target=_poll, args=(ep, jid), daemon=True).start()
    return job
