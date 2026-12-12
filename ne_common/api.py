"""ネクストエンジンAPIの接続とトークン管理

- トークンは環境変数 NE_ACCESS_TOKEN / NE_REFRESH_TOKEN（= GitHub Secrets）から読む
- API が新しいトークンを返したら NE_TOKEN_FILE（既定: リポジトリ直下 ne_tokens_out.json）に書く。
  同じジョブ内の次のスクリプトはこのファイルを優先して読むので、複数ステップで呼んでも食い違わない。
  ジョブの最後のステップがこのファイルを Secrets に書き戻す（.github/workflows 参照）。
- refresh_token の期限は3日。keepalive.yml が毎日1回呼んで延命している。
"""
import json
import os
import time
from pathlib import Path

import requests

API = "https://api.next-engine.org"
TOKEN_FILE = Path(os.environ.get("NE_TOKEN_FILE") or Path(__file__).resolve().parent.parent / "ne_tokens_out.json")


class NeAuthError(Exception):
    """トークン切れ。Mac で setup_github_tokens.py をやり直す必要がある"""


class NeApiError(Exception):
    pass


def _load():
    if TOKEN_FILE.exists():
        return json.loads(TOKEN_FILE.read_text())
    return {"access_token": os.environ.get("NE_ACCESS_TOKEN", ""), "refresh_token": os.environ.get("NE_REFRESH_TOKEN", "")}


def _save_if_changed(tok, js):
    a, r = js.get("access_token"), js.get("refresh_token")
    if a and r and (a != tok["access_token"] or r != tok["refresh_token"]):
        tok.update(access_token=a, refresh_token=r)
        TOKEN_FILE.write_text(json.dumps(tok))


def call(endpoint, params=None, retry=3):
    """API を1回呼ぶ（混雑時は待って再試行）。成功時のレスポンス(dict)を返す"""
    tok = _load()
    if not tok.get("access_token"):
        raise NeAuthError("NE_ACCESS_TOKEN / NE_REFRESH_TOKEN が設定されていません")
    last = None
    for i in range(retry):
        r = requests.post(API + endpoint, data={**tok, "wait_flag": "1", **(params or {})}, timeout=180)
        r.raise_for_status()
        js = r.json()
        _save_if_changed(tok, js)
        if js.get("result") == "success":
            return js
        if js.get("result") == "redirect":
            raise NeAuthError("トークンの有効期限切れ。Mac で setup_github_tokens.py を実行し直してください")
        last = js
        if str(js.get("code", "")).startswith("003"):  # 混雑
            time.sleep(10 * (i + 1))
            continue
        break
    raise NeApiError(f"{last.get('code')}: {last.get('message')}")


def search_all(endpoint, fields, conditions=None, limit=10000):
    """検索APIをページングして全件取得"""
    rows, offset = [], 0
    while True:
        js = call(endpoint, {"fields": ",".join(fields), "offset": str(offset), "limit": str(limit), **(conditions or {})})
        data = js.get("data") or []
        rows += data
        if len(data) < limit:
            return rows
        offset += limit
