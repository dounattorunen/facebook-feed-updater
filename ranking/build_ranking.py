"""受注明細から人気ランキングを作り ranking.json を書き出す

  python build_ranking.py                 … APIから取得して作成
  python build_ranking.py --rows x.csv    … 手元のCSV（ne_tool の data/order_rows_api.csv）で試す
公開するのは順位・商品名・画像・価格・リンクだけ（売上金額・点数は出さない）"""
import argparse
import csv
import datetime as dt
import json
import re
from collections import defaultdict
from zoneinfo import ZoneInfo

import yaml

JST = ZoneInfo("Asia/Tokyo")
FIELDS = [
    "receive_order_row_receive_order_id", "receive_order_row_goods_id", "receive_order_row_goods_name",
    "receive_order_row_quantity", "receive_order_row_unit_price", "receive_order_row_sub_total_price",
    "receive_order_row_cancel_flag", "receive_order_row_deleted_flag",
    "receive_order_shop_id", "receive_order_date", "receive_order_cancel_type_id",
    "goods_representation_id", "goods_selling_price", "goods_display_price", "goods_tag",
]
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


def fetch_rows(start, end):
    import ne_api
    cond = {"receive_order_date-gte": f"{start} 00:00:00", "receive_order_date-lt": f"{end + dt.timedelta(days=1)} 00:00:00"}
    return ne_api.search_all("/api_v1_receiveorder_row/search", FIELDS, cond)


def build(rows, cfg, start, end, info):
    shops = {str(s) for s in cfg["target_shops"]}
    ex_kw = cfg.get("exclude_name_keywords") or []
    code_kw = [k.lower() for k in cfg.get("exclude_goods_code_keywords") or []]
    ex_codes = {c.upper() for c in cfg.get("exclude_codes") or []}
    agg = defaultdict(lambda: {"qty": 0, "amt": 0.0, "names": defaultdict(int), "tag": "", "price": 0.0})
    for r in rows:
        d = str(r.get("receive_order_date", ""))[:10]
        if not (str(start) <= d <= str(end)):
            continue
        if str(r.get("receive_order_cancel_type_id")) != "0" or str(r.get("receive_order_row_cancel_flag")) == "1" \
                or str(r.get("receive_order_row_deleted_flag")) == "1":
            continue
        if str(r.get("receive_order_shop_id")) not in shops:
            continue
        disp, sell, unit = num(r.get("goods_display_price")), num(r.get("goods_selling_price")), num(r.get("receive_order_row_unit_price"))
        if disp <= 0 or unit < disp * float(cfg["proper_price_ratio"]):
            continue
        if cfg.get("exclude_marked_down_goods") and 0 < sell < disp:
            continue
        code = str(r.get("goods_representation_id") or r.get("receive_order_row_goods_id")).strip()
        gid = str(r.get("receive_order_row_goods_id", "")).lower()
        if any(k in gid or k in code.lower() for k in code_kw) or code.upper() in ex_codes:
            continue
        name = clean_name(r.get("receive_order_row_goods_name", ""))
        if any(k in name for k in ex_kw):
            continue
        a = agg[code]
        a["qty"] += num(r.get("receive_order_row_quantity"))
        a["amt"] += num(r.get("receive_order_row_sub_total_price"))
        # 商品名は本店(bath-ec.com)の名前を優先（楽天のSEO用の長い名前を避ける）
        a["names"][name] += 1000 if str(r.get("receive_order_shop_id")) == str(cfg.get("name_source_shop", "10")) else 1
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
            "code": pi.get("code") or "No." + re.sub(r"-.*$", "", code).upper(),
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", help="受注明細CSV（試験用）")
    ap.add_argument("--end", help="集計終了日 YYYY-MM-DD（省略時は前日）")
    a = ap.parse_args()
    cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    info = json.load(open("product_info.json", encoding="utf-8"))
    end = dt.date.fromisoformat(a.end) if a.end else dt.datetime.now(JST).date() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=int(cfg["period_days"]) - 1)
    rows = list(csv.DictReader(open(a.rows, encoding="utf-8-sig"))) if a.rows else fetch_rows(start, end)
    out, unknown = build(rows, cfg, start, end, info)
    if len(out["all"]) < 5:
        raise SystemExit(f"ランキングが{len(out['all'])}件しかないため更新を中止します（データ取得の異常の可能性）")
    json.dump(out, open("ranking.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"集計 {start}〜{end} / 明細 {len(rows)}件 / 総合{len(out['all'])}件")
    for it in out["all"]:
        print(f"  {it['rank']:>2}. {it['id']:<12} {it['brand']} {it['name']}")
    if unknown:
        print("※ product_info.json に無い商品（タグ・レビュー未登録）:", ", ".join(unknown))


if __name__ == "__main__":
    main()
