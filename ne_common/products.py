"""受注の商品コードを、サイトの商品ページの品番にまとめる（ランキング・サイト内検索で共通のルール）"""
import json
import urllib.request

SEARCH_INDEX_URL = "https://www.bath-ec.com/search/search_index.json"


def site_ids(url=SEARCH_INDEX_URL):
    """サイトの商品ページの品番一覧（search_index.json の items[].id と oos[].id、小文字）"""
    with urllib.request.urlopen(url, timeout=60) as r:
        d = json.load(r)
    return {str(i["id"]).lower() for i in d.get("items", [])} | {str(o["id"]).lower() for o in d.get("oos", [])}


def page_id(code, model, ids):
    """例: 474281sale240bl-br（型番 474281）→ 474281sale
    サイトの品番のうち、商品コードの先頭と一致し、型番で始まる最も長いもの。無ければ型番（小文字）"""
    code, model = str(code or "").lower(), str(model or "").lower()
    c = [i for i in ids if code.startswith(i) and (not model or i.startswith(model))]
    if c:
        return max(c, key=len)
    return model or None
