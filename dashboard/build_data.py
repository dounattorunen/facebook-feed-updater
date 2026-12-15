"""売上ダッシュボード用のデータ（data.json）を作る

- ネクストエンジンの受注明細（キャンセル・削除を除く）を2年前の12月1日から今日まで取り、日×店舗×商品で集計する
- 売上 = 明細の小計（商品代のみ。送料・手数料は含まない）、日付 = 受注日
- セール = 単価が定価（商品マスタ）の 75% 未満の明細（人気ランキングと同じ基準）
- 色・サイズ = 商品ページの選択肢マスタ（商品コード = ページコード + 横軸(サイズ) + 縦軸(色)）
- 在庫 = 在庫マスタのフリー在庫数
個人情報は取得しない。このリポジトリは公開なので、数字はログに出さない。
"""
import argparse
import collections
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ne_common import api  # noqa: E402
from ne_common.orders import fetch_order_rows, shop_names  # noqa: E402
from ne_common.products import page_id, site_ids  # noqa: E402
from ranking.build_ranking import brand_of, clean_name  # noqa: E402

JST = ZoneInfo("Asia/Tokyo")
SALE_RATIO = 0.75
NAME_SHOP = "10"                     # 商品名は本店の表記を優先


def fetch_variations():
    rows = api.search_all("/api_v1_master_goods_page_variation/search",
                          ["goods_page_goods_code", "goods_page_v_horizontal_name", "goods_page_v_horizontal_value",
                           "goods_page_v_vertical_name", "goods_page_v_vertical_value", "goods_page_v_display_order"])
    out = {}
    for r in rows:
        code = str(r["goods_page_goods_code"] or "").lower()
        h, v = str(r["goods_page_v_horizontal_value"] or ""), str(r["goods_page_v_vertical_value"] or "")
        out[(code + h + v).lower()] = {"page": code, "size": r["goods_page_v_horizontal_name"] or h,
                                       "color": r["goods_page_v_vertical_name"] or v,
                                       "order": int(r.get("goods_page_v_display_order") or 0)}
    return out


def fetch_stock():
    rows = api.search_all("/api_v1_master_stock/search", ["stock_goods_id", "stock_free_quantity"],
                          {"stock_deleted_flag-eq": "0"})
    return {str(r["stock_goods_id"]).lower(): int(float(r["stock_free_quantity"] or 0)) for r in rows}


def build(rows, shops, ids, cfg, variations, stock, start, end, now):
    days = (end - start).days + 1
    shop_ids = sorted({r["shop_id"] for r in rows}, key=lambda x: int(x))
    s_idx = {s: i for i, s in enumerate(shop_ids)}
    brands, b_idx = [], {}
    prods, p_idx = [], {}
    names = collections.defaultdict(collections.Counter)
    facts = collections.defaultdict(lambda: [0, 0.0])          # (d, s, p, sale) -> [qty, amount]
    orders = collections.defaultdict(set)                       # (d, s, b) -> {order_id}
    orders_all = collections.defaultdict(set)                   # (d, s) -> {order_id}
    vqty = collections.defaultdict(int)                         # (d, goods_id) -> qty
    goods_pid = {}
    for r in rows:
        d = (dt.date.fromisoformat(r["order_date"][:10]) - start).days
        if not 0 <= d < days:
            continue
        gid = str(r["goods_id"]).lower()
        pid = page_id(gid, r.get("model_number"), ids) or gid
        if pid not in p_idx:
            p_idx[pid] = len(prods)
            prods.append({"id": pid, "b": None})
        p = p_idx[pid]
        brand = brand_of(r.get("goods_tag"), cfg) or "その他"
        if brand not in b_idx:
            b_idx[brand] = len(brands)
            brands.append(brand)
        if prods[p]["b"] is None:
            prods[p]["b"] = b_idx[brand]
        names[p][clean_name(r.get("goods_name", ""))] += 1000 if r["shop_id"] == NAME_SHOP else 1
        disp, unit = r.get("display_price") or 0, r.get("unit_price") or 0
        sale = 1 if disp > 0 and unit < disp * SALE_RATIO else 0
        f = facts[(d, s_idx[r["shop_id"]], p, sale)]
        f[0] += r["quantity"]
        f[1] += r["subtotal"]
        orders[(d, s_idx[r["shop_id"]], prods[p]["b"])].add(r["order_id"])
        orders_all[(d, s_idx[r["shop_id"]])].add(r["order_id"])
        vqty[(d, gid)] += r["quantity"]
        goods_pid[gid] = p
    for i, pr in enumerate(prods):
        pr["n"] = names[i].most_common(1)[0][0] if names[i] else pr["id"]

    # 色・サイズ：売れた商品の選択肢（売れていない選択肢も在庫があれば載せる）
    variants, v_idx = [], {}
    def add_variant(gid, p):
        if gid in v_idx:
            return v_idx[gid]
        va = variations.get(gid, {})
        v_idx[gid] = len(variants)
        variants.append([p, va.get("color", ""), va.get("size", ""), stock.get(gid), va.get("order", 9999), gid])
        return v_idx[gid]
    for gid, p in goods_pid.items():
        add_variant(gid, p)
    page_pid = {}
    for gid, p in goods_pid.items():
        pg = variations.get(gid, {}).get("page")
        if pg:
            page_pid[pg] = p
    for gid, va in variations.items():
        p = page_pid.get(va["page"])
        if p is not None and gid not in v_idx and (stock.get(gid) or 0) > 0:
            add_variant(gid, p)

    return {
        "updated": now.strftime("%Y-%m-%d %H:%M"),
        "start": str(start), "end": str(end), "days": days,
        "shops": [shops.get(s, {}).get("name") or s for s in shop_ids],
        "brands": brands,
        "products": [[pr["id"], pr["n"], pr["b"]] for pr in prods],
        # f: [日, 店舗, 商品, セール(1), 点数, 売上]
        "f": [[d, s, p, sl, q, round(a)] for (d, s, p, sl), (q, a) in sorted(facts.items())],
        # o: [日, 店舗, ブランド, 注文数]（ブランドを含む注文の数）/ oa: [日, 店舗, 注文数]
        "o": [[d, s, b, len(v)] for (d, s, b), v in sorted(orders.items())],
        "oa": [[d, s, len(v)] for (d, s), v in sorted(orders_all.items())],
        # v: [商品, 色, サイズ, フリー在庫(None=不明), 表示順, 商品コード] / vf: [日, 選択肢, 点数]
        "v": variants,
        "vf": [[d, v_idx[g], q] for (d, g), q in sorted(vqty.items())],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/data.json")
    a = ap.parse_args()
    now = dt.datetime.now(JST)
    end = now.date()                                   # 今日の途中までを含める
    # 2年前の12月1日から持つ（「今年」の前年同期・前期間まで比べられるように。例：2026年なら2024-12-01〜）
    start = dt.date(end.year - 2, 12, 1)
    cfg = yaml.safe_load(open(ROOT / "ranking" / "config.yaml", encoding="utf-8"))
    rows = fetch_order_rows(None, start, end, extra=["goods_name", "subtotal", "display_price", "goods_tag"])
    data = build(rows, shop_names(), site_ids(), cfg, fetch_variations(), fetch_stock(), start, end, now)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("data.json を作りました")      # 数字は出さない


if __name__ == "__main__":
    main()
