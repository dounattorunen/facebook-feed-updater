"""出荷ベースの売上CSV（商品計・ポイント・他費用）を作る

ネクストエンジンの「売上情報 → 出荷ベース」の商品計分析・ポイント分析・他費用分析で、
月を選んで日別に出したときにダウンロードできるCSVと同じ形にする（権藤さん用）。

  python daily_orders/build_shipping_csv.py --date 2026-12-17   … 12/1〜12/17 の日別（その日までの月初から）

- 対象：出荷確定日がその日の伝票（受注状態=出荷確定済・キャンセル以外）
- 行：その月の1日〜指定日のうち、出荷のあった日だけ（画面のCSVと同じ）
- 列：dt・合計・店舗ごと（ネクストエンジンで削除していない店舗。見出しは「ID：店舗略名」）
- 文字コード Shift-JIS（CP932）、改行 CRLF、数字はカンマ区切り
- 2026/12/17 分で、画面の3つのCSVと店舗ごとの数字まで一致することを確認済み
このリポジトリは公開なので、数字はログに出さない。
"""
import argparse
import collections
import csv
import datetime as dt
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ne_common.orders import fetch_orders, shop_names  # noqa: E402

KINDS = [("goods", "goods_amount"), ("point", "point_amount"), ("other", "other_amount")]   # 商品計・ポイント・他費用
SHIPPED = ["50"]           # 受注状態区分 50 = 出荷確定済


def build(orders, shops, start, end):
    cols = sorted((k for k, v in shops.items() if not v.get("deleted")), key=int)
    head = ["dt", "合計"] + [f"{k}：{(shops[k]['abbr'] or shops[k]['name'])[:5].upper()}" for k in cols]
    sums = {k: collections.defaultdict(lambda: collections.defaultdict(int)) for k, _ in KINDS}
    days = set()
    for o in orders:
        day = dt.date.fromisoformat(o["send_date"][:10])
        if not start <= day <= end:
            continue
        days.add(day)
        for k, f in KINDS:
            sums[k][day][o["shop_id"]] += o[f]
    out = {}
    for k, _ in KINDS:
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(head)
        for day in sorted(days):
            vals = [sums[k][day].get(c, 0) for c in cols]
            w.writerow([f"{day.year}/{day.month}/{day.day}", f"{sum(sums[k][day].values()):,}"] + [f"{v:,}" for v in vals])
        out[k] = buf.getvalue().encode("cp932", errors="replace")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="この日まで（その月の1日から）")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    end = dt.date.fromisoformat(a.date)
    start = end.replace(day=1)
    orders = fetch_orders(start, end, by="send", status_ids=SHIPPED)
    files = build(orders, shop_names(), start, end)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for k, b in files.items():
        (out / f"ne_ship_{k}_{end:%Y%m%d}.csv").write_bytes(b)
    print("出荷ベースのCSVを作りました")      # 数字は出さない


if __name__ == "__main__":
    main()
