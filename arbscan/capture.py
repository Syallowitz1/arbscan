"""Turn a browser 'Copy as cURL (bash)' command into a saved request for theScore Bet."""
from __future__ import annotations

import json
import shlex

_DROP_HEADERS = {"content-length", "accept-encoding", "host", "connection", "priority"}


def parse_curl(cmd: str) -> dict:
    cmd = cmd.strip().replace("\\\r\n", " ").replace("\\\n", " ")
    tokens = shlex.split(cmd)
    if tokens and tokens[0] == "curl":
        tokens = tokens[1:]
    url, method, data = None, None, None
    headers: dict[str, str] = {}
    i = 0
    takes_value = {"-X", "--request", "-H", "--header", "-d", "--data", "--data-raw", "--data-binary",
                   "--data-ascii", "-b", "--cookie", "-A", "--user-agent", "-e", "--referer", "--url"}
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if t in ("-X", "--request"):
            method = nxt.upper()
        elif t in ("-H", "--header"):
            if ":" in nxt:
                k, v = nxt.split(":", 1)
                if k.strip().lower() not in _DROP_HEADERS:
                    headers[k.strip()] = v.strip()
        elif t in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii"):
            data = nxt[1:] if nxt.startswith("$") else nxt
        elif t in ("-b", "--cookie"):
            headers["Cookie"] = nxt
        elif t in ("-A", "--user-agent"):
            headers["User-Agent"] = nxt
        elif t in ("-e", "--referer"):
            headers["Referer"] = nxt
        elif t == "--url":
            url = nxt
        elif not t.startswith("-") and url is None and t.startswith("http"):
            url = t
            i += 1
            continue
        if t in takes_value:
            i += 2
        else:
            i += 1
    if not url:
        raise ValueError("no URL found in the curl command")
    body = None
    if data is not None:
        try:
            body = json.loads(data)
        except ValueError:
            body = data
    return {"method": method or ("POST" if data is not None else "GET"), "url": url, "headers": headers,
            "body": body}
