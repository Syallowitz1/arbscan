"""HTTP fetching with browser-like headers, polite pacing, and record/replay.

--dump DIR    saves every response to DIR so a broken parser can be fixed from real data.
--replay DIR  answers every request from DIR instead of the network (for testing/debugging).
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlencode

try:  # curl_cffi mimics a real Chrome TLS fingerprint, which gets past most bot filters.
    from curl_cffi import requests as _creq  # type: ignore
except Exception:  # pragma: no cover
    _creq = None
try:
    import requests as _requests  # type: ignore
except Exception:  # pragma: no cover
    _requests = None

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
BASE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class FetchError(Exception):
    pass


class BlockedError(FetchError):
    pass


class ReplayMiss(FetchError):
    pass


def _key(method: str, url: str, params: Optional[dict], body: Any) -> str:
    raw = method.upper() + " " + url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
    if body is not None:
        raw += " " + (body if isinstance(body, str) else json.dumps(body, sort_keys=True))
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:40]


class Fetcher:
    def __init__(self, dump_dir: Optional[str] = None, replay_dir: Optional[str] = None,
                 timeout: float = 20.0, min_gap: float = 0.6, verbose: bool = False):
        self.dump_dir, self.replay_dir = dump_dir, replay_dir
        self.timeout, self.min_gap, self.verbose = timeout, min_gap, verbose
        self._local = threading.local()
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._replay_index: dict[str, str] = {}
        if replay_dir:
            for fn in os.listdir(replay_dir):
                if fn.endswith(".json"):
                    k = fn.rsplit("_", 1)[-1][:-5]
                    self._replay_index[k] = os.path.join(replay_dir, fn)
        if dump_dir:
            os.makedirs(dump_dir, exist_ok=True)
        self.backend = "replay" if replay_dir else ("curl_cffi" if _creq else ("requests" if _requests else "none"))

    # one session per thread (sessions aren't thread-safe), one thread per book
    def _session(self):
        s = getattr(self._local, "session", None)
        if s is None:
            if _creq is not None:
                s = _creq.Session(impersonate="chrome")
            elif _requests is not None:
                s = _requests.Session()
            else:
                raise FetchError("Install curl_cffi or requests:  pip install -r requirements.txt")
            self._local.session = s
        return s

    def _pace(self, book: str):
        with self._lock:
            now = time.monotonic()
            start = max(now, self._last.get(book, 0.0) + self.min_gap + random.uniform(0, 0.4))
            self._last[book] = start
        if start > now:
            time.sleep(start - now)

    def request(self, book: str, url: str, *, params: Optional[dict] = None, headers: Optional[dict] = None,
                method: str = "GET", body: Any = None, want: str = "json") -> Any:
        tag = {hk: hv for hk, hv in (headers or {}).items() if hk.lower().startswith("x-bwin-") and hk.lower().endswith("-api")}
        k = _key(method, url, params, body if not tag else {"body": body, "hdr": tag})
        if self.replay_dir is not None:
            path = self._replay_index.get(k)
            if not path:
                raise ReplayMiss(f"no recorded response for {method} {url}")
            with open(path) as f:
                rec = json.load(f)
            return self._decode(rec["status"], rec["body"], url, want)

        self._pace(book)
        h = dict(BASE_HEADERS)
        if want == "text":
            h["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        h.update(headers or {})
        sess = self._session()
        t0 = time.monotonic()
        try:
            if method.upper() == "POST":
                data = body if isinstance(body, str) else json.dumps(body)
                h.setdefault("Content-Type", "application/json")
                resp = sess.post(url, params=params, headers=h, data=data, timeout=self.timeout)
            else:
                resp = sess.get(url, params=params, headers=h, timeout=self.timeout)
        except Exception as e:  # network errors
            host = url.split("//")[-1].split("/")[0]
            detail = f": {e}" if self.verbose else " (run with --verbose for details)"
            raise FetchError(f"couldn't connect to {host}{detail}") from e
        status, text = resp.status_code, resp.text
        if self.verbose:
            print(f"  [{book}] {status} {method} {resp.url if hasattr(resp, 'url') else url} "
                  f"({len(text)//1024} KB, {time.monotonic()-t0:.1f}s)")
        if self.dump_dir:
            fn = f"{book}_{_slug(url.split('//')[-1])}_{k}.json"
            with open(os.path.join(self.dump_dir, fn), "w") as f:
                json.dump({"book": book, "method": method, "url": url, "params": params, "body_sent": body,
                           "status": status, "fetched_at": datetime.now(timezone.utc).isoformat(),
                           "body": text}, f)
        return self._decode(status, text, url, want)

    @staticmethod
    def _decode(status: int, text: str, url: str, want: str):
        if status in (401, 403, 429):
            raise BlockedError(f"HTTP {status} from {url.split('?')[0]} (blocked or rate-limited)")
        if status >= 400:
            raise FetchError(f"HTTP {status} from {url.split('?')[0]}")
        if want == "text":
            return text
        try:
            return json.loads(text)
        except ValueError as e:
            snippet = text[:120].replace("\n", " ")
            raise FetchError(f"non-JSON response from {url.split('?')[0]}: {snippet!r}") from e
