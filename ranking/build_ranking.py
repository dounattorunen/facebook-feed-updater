"""受注明細から人気ランキングを作り ranking.json を書き出す

  python build_ranking.py                 … APIから取得して作成
  python build_ranking.py --rows x.csv    … 手元のCSV（ne_tool の data/order_rows_api.csv）で試す
公開するのは順位・商品名・画像・価格・リンクだけ（売上金額・点数は出さない）
前週比：7日前までの28日間でも同じ集計をして、順位の動き（move/prev）を付ける"""
import argparse
import csv
import datetime as dt
import json
import re
from collections import defaultdict
from zoneinfo import ZoneInfo

import yaml

from ne_common.products import page_id, site_ids

JST = ZoneInfo("Asia/Tokyo")
ITEM_URL = "https://www.bath-ec.com/fs/bath/{id}"
IMG_URL = "https://bath.fs-storage.jp/fs2cabinet/{p}/{id}/{id}-m-01-pl.jpg"


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def clean_name(n):
    n = re.split(r"[※＊]", str(n))[0].replace("\u3000", " ")
    n = re.sub(r" {2,}", " ", n)
    n = re.sub(r"[/／]\s*(スペシャルセール|セール|SALE).*$", "", n)
    return n.strip()


def strip_code_brand(n, brand):
    n = re.sub(r"^(No|NO)\.?\s*[0-9A-Za-z\-]+\s*", "", n.replace("\u3000", " "))
    n = re.sub(r"\s*【[^】]*】", "", n)
    for w in [brand, "クロールバリエ", "ニューモ", "newmo", "バスルーム", "バスクラフト", "elevage"]:
        if w and n.startswith(w):
            n = n[len(w):].strip()
    return n


def brand_of(tag, cfg):
    for t in re.findall(r"\[([^\]]+)\]", str(tag or "")):
        b = cfg["brand_tags"].get(t.strip().upper())
        if b:
            return b
    return ""


def fetch_rows(cfg, start, end):
    from ne_common.orders import fetch_order_rows
    return fetch_order_rows(cfg["target_shops"], start, end,
                            extra=["goods_name", "subtotal", "display_price", "selling_price", "goods_tag"])


def csv_rows(path):
    """ne_tool のキャッシュCSV（APIの項目名のまま）を fetch_order_rows と同じ形にする（試験用）"""
    m = {"order_id": "receive_order_row_receive_order_id", "order_date": "receive_order_date",
         "shop_id": "receive_order_shop_id", "goods_id": "receive_order_row_goods_id",
         "model_number": "goods_model_number", "quantity": "receive_order_row_quantity",
         "unit_price": "receive_order_row_unit_price", "goods_name": "receive_order_row_goods_name",
         "subtotal": "receive_order_row_sub_total_price", "display_price": "goods_display_price",
         "selling_price": "goods_selling_price", "goods_tag": "goods_tag"}
    out = []
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        if r["receive_order_cancel_type_id"] != "0" or r["receive_order_row_cancel_flag"] == "1" \
                or r["receive_order_row_deleted_flag"] == "1":
            continue
        row = {k: r.get(v, "") for k, v in m.items()}
        if not row["model_number"]:  # 古いキャッシュには型番が無いので代表商品コードで代用
            row["model_number"] = re.sub(r"sale.*$", "", r.get("goods_representation_id", "")).lower()
        out.append(row)
    return out


def build(rows, cfg, start, end, info, ids):
    shops = {str(s) for s in cfg["target_shops"]}
    ex_kw = cfg.get("exclude_name_keywords") or []
    code_kw = [k.lower() for k in cfg.get("exclude_goods_code_keywords") or []]
    ex_codes = {c.upper() for c in cfg.get("exclude_codes") or []}
    agg = defaultdict(lambda: {"qty": 0, "amt": 0.0, "names": defaultdict(int), "tag": "", "price": 0.0})
    for r in rows:
        d = str(r["order_date"])[:10]
        if not (str(start) <= d <= str(end)) or str(r["shop_id"]) not in shops:
            continue
        disp, sell, unit = num(r.get("display_price")), num(r.get("selling_price")), num(r.get("unit_price"))
        if disp <= 0 or unit < disp * float(cfg["proper_price_ratio"]):
            continue
        if cfg.get("exclude_marked_down_goods") and 0 < sell < disp:
            continue
        gid = str(r["goods_id"]).lower()
        # 商品ページの品番にまとめる（サイト内検索と共通のルール）
        code = page_id(gid, r.get("model_number"), ids) or gid
        if any(k in gid or k in code for k in code_kw) or code.upper() in ex_codes:
            continue
        name = clean_name(r.get("goods_name", ""))
        if any(k in name for k in ex_kw):
            continue
        a = agg[code]
        a["qty"] += num(r.get("quantity"))
        a["amt"] += num(r.get("subtotal"))
        # 商品名は本店(bath-ec.com)の名前を優先（楽天のSEO用の長い名前を避ける）
        a["names"][name] += 1000 if str(r["shop_id"]) == str(cfg.get("name_source_shop", "10")) else 1
        a["tag"] = a["tag"] or r.get("goods_tag", "")
        a["price"] = max(a["price"], disp)
    key = "qty" if cfg.get("rank_by", "quantity") == "quantity" else "amt"
    ranked = sorted(agg.items(), key=lambda kv: (kv[1][key], kv[1]["amt"]), reverse=True)

    items = []
    for code, a in ranked:
        uid = code.lower()
        pi = info.get(uid, {})
        raw = max(a["names"], key=a["names"].get)
        brand = pi.get("brand") or brand_of(a["tag"], cfg)
        items.append({
            "id": uid, "url": ITEM_URL.format(id=uid), "image": IMG_URL.format(p=uid[:3], id=uid),
            "brand": brand,
            "name": pi.get("name") or strip_code_brand(raw, brand),
            "top_name": pi.get("top_name") or raw,
            "code": pi.get("code") or "No." + re.sub(r"(sale)?(-.*)?$", "", code).upper(),
            "price": int(round(a["price"] * (1 + float(cfg.get("tax_rate", 0.1))))),
            "tags": pi.get("tags", []), "rating": pi.get("rating"), "review_count": pi.get("review_count", 0),
            "_cat": next((c["key"] for c in cfg["categories"] if any(k in raw for k in c["keywords"])), ""),
            "_known": uid in info,
        })
    def ranked_list(lst, n):
        return [{"rank": i, **{k: v for k, v in it.items() if not k.startswith("_")}} for i, it in enumerate(lst[:n], 1)]
    out = {
        "updated": dt.datetime.now(JST).strftime("%Y-%m-%d"),
        "period": {"start": str(start), "end": str(end)},
        "all": ranked_list(items, int(cfg["top_n"])),
        "categories": [{"key": c["key"], "label": c["label"],
                        "items": ranked_list([i for i in items if i["_cat"] == c["key"]], int(cfg["category_top_n"]))}
                       for c in cfg["categories"]],
    }
    shown = {i["id"] for i in out["all"]} | {i["id"] for c in out["categories"] for i in c["items"]}
    unknown = [i["id"] for i in items if i["id"] in shown and not i["_known"]]
    return out, unknown


def add_moves(cur, prev):
    """前週の順位と比べて move（up/down/same/new）と prev（前週の順位）を付ける"""
    def mark(items, before):
        pos = {it["id"]: it["rank"] for it in before}
        for it in items:
            p = pos.get(it["id"])
            it["prev"] = p
            it["move"] = "new" if p is None else "up" if it["rank"] < p else "down" if it["rank"] > p else "same"
    mark(cur["all"], prev["all"])
    before = {c["key"]: c["items"] for c in prev["categories"]}
    for c in cur["categories"]:
        mark(c["items"], before.get(c["key"], []))
    cur["compare"] = prev["period"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", help="受注明細CSV（試験用・ne_tool の data/order_rows_api.csv）")
    ap.add_argument("--ids", help="サイトの品番一覧（試験用・search_index.json を保存したもの）")
    ap.add_argument("--end", help="集計終了日 YYYY-MM-DD（省略時は前日）")
    a = ap.parse_args()
    cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    info = json.load(open("product_info.json", encoding="utf-8"))
    end = dt.date.fromisoformat(a.end) if a.end else dt.datetime.now(JST).date() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=int(cfg["period_days"]) - 1)
    if a.ids:
        d = json.load(open(a.ids, encoding="utf-8"))
        ids = {str(i["id"]).lower() for i in d.get("items", [])} | {str(o["id"]).lower() for o in d.get("oos", [])}
    else:
        ids = site_ids()
    pend = end - dt.timedelta(days=7)          # 前週の集計期間（比較用）
    pstart = start - dt.timedelta(days=7)
    rows = csv_rows(a.rows) if a.rows else fetch_rows(cfg, pstart, end)
    out, unknown = build(rows, cfg, start, end, info, ids)
    prev, _ = build(rows, cfg, pstart, pend, info, ids)
    # 前週分のデータが足りないとき（試験用CSVが短いなど）は比較しない
    if rows and len(prev["all"]) >= 5 and min(str(r["order_date"])[:10] for r in rows) <= str(pstart + dt.timedelta(days=2)):
        add_moves(out, prev)
    if len(out["all"]) < 5:
        raise SystemExit(f"ランキングが{len(out['all'])}件しかないため更新を中止します（データ取得の異常の可能性）")
    json.dump(out, open("ranking.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"集計 {start}〜{end} / 明細 {len(rows)}件 / サイトの品番 {len(ids)}件 / 総合{len(out['all'])}件")
    for it in out["all"]:
        mv = {"up": f"↑(前週{it.get('prev')}位)", "down": f"↓(前週{it.get('prev')}位)", "same": "→", "new": "初登場"}.get(it.get("move"), "")
        print(f"  {it['rank']:>2}. {it['id']:<12} {mv:<12} {it['brand']} {it['name']}")
    if unknown:
        print("※ product_info.json に無い商品（タグ・レビュー未登録）:", ", ".join(unknown))


if __name__ == "__main__":
    main()
