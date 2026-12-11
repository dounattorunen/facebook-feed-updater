"""ネクストエンジンAPI（GitHub Actions 用）
トークンは環境変数 NE_ACCESS_TOKEN / NE_REFRESH_TOKEN から読み、
API が新しいトークンを返したら tokens_out.json に書き出す（ワークフローが Secrets に書き戻す）"""
import json
import os
import time

import requests

API = "https://api.next-engine.org"
OUT = "tokens_out.json"
_tok = {"access_token": os.environ.get("NE_ACCESS_TOKEN", ""), "refresh_token": os.environ.get("NE_REFRESH_TOKEN", "")}


class AuthExpired(Exception):
    pass


def _save(js):
    if js.get("access_token") and js.get("refresh_token") and (
            js["access_token"] != _tok["access_token"] or js["refresh_token"] != _tok["refresh_token"]):
        _tok.update(access_token=js["access_token"], refresh_token=js["refresh_token"])
        with open(OUT, "w") as f:
            json.dump(_tok, f)


def call(endpoint, params=None):
    for i in range(3):
        r = requests.post(API + endpoint, data={**_tok, "wait_flag": "1", **(params or {})}, timeout=180)
        r.raise_for_status()
        js = r.json()
        _save(js)
        if js.get("result") == "success":
            return js
        if js.get("result") == "redirect":
            raise AuthExpired("トークンの有効期限切れ。setup_github_tokens.py で再登録してください")
        if str(js.get("code", "")).startswith("003"):
            time.sleep(10 * (i + 1)); continue
        raise RuntimeError(f"{js.get('code')}: {js.get('message')}")
    raise RuntimeError("APIが混雑しています")


def search_all(endpoint, fields, cond=None, limit=10000):
    rows, off = [], 0
    while True:
        js = call(endpoint, {"fields": ",".join(fields), "offset": str(off), "limit": str(limit), **(cond or {})})
        rows += js.get("data") or []
        if len(js.get("data") or []) < limit:
            return rows
        off += limit
