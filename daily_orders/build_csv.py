"""前日の受注一覧CSV（ネクストエンジンの受注伝票画面から出力するCSVと同じ28列）を作る

  python daily_orders/build_csv.py                    … 前日分（日本時間）
  python daily_orders/build_csv.py --date 2026-12-14  … 日付を指定

権藤さんの売上集計（uriage_shukei.bat）がそのまま読める形にする：
- 列名・列の並びは画面のCSVと同じ。文字コードは Shift-JIS（CP932）、改行は CRLF
- 条件も画面と同じ：受注日が対象日、受注キャンセル区分=0、全店舗
- 個人情報の列（購入者名・送り先・備考など）は列だけ残して空欄。API でも取得しない

このリポジトリは公開なので、金額・件数は画面（ログ）に出さない。
"""
import argparse
import csv
import datetime as dt
import io
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ne_common.orders import fetch_orders, shop_names  # noqa: E402

JST = ZoneInfo("Asia/Tokyo")
HEADER = ["伝票番号", "ﾋﾟｯｷﾝｸﾞ指示内容", "受注日", "出荷確定日", "納品書印刷指示日", "納品書発行日", "状態",
          "受注番号", "店舗", "受注担当者", "購入者名", "商品計", "税金", "発送料", "手数料", "他費用", "ポイント数",
          "総合計", "送り先名", "送り先〒", "送り先住所", "発送方法", "支払方法", "発送伝票番号", "備考", "重要",
          "重要ﾁｪｯｸ者", "受注分類タグ"]


def _dt(v):
    v = (v or "").strip()
    if not v or v.startswith("0000"):
        return None
    try:
        return dt.datetime.fromisoformat(v.replace("/", "-"))
    except ValueError:
        return None


def fmt_datetime(v):          # 2026/12/14 6:27（画面のCSVをExcelで保存した形に合わせる）
    d = _dt(v)
    return f"{d:%Y/%m/%d} {d.hour}:{d:%M}" if d else ""


def fmt_date(v):              # 2026/12/15
    d = _dt(v)
    return f"{d:%Y/%m/%d}" if d else ""


def fmt_instruct(v):          # 未設定は 0000/00/00
    d = _dt(v)
    return f"{d:%Y/%m/%d}" if d else "0000/00/00"


def fmt_num(n):               # 14,000
    return f"{int(n):,}"


def fmt_important(v):
    return "重要" if str(v) == "1" else ""


def rows_for(orders, shops):
    out = []
    for o in orders:
        out.append([
            o["order_id"], "",                                   # ピッキング指示内容は出さない
            fmt_datetime(o["order_date"]), fmt_date(o["send_date"]),
            fmt_instruct(o["statement_instruct_date"]), fmt_datetime(o["statement_print_date"]),
            o["status"], o["shop_order_no"],
            shops.get(o["shop_id"], {}).get("abbr") or shops.get(o["shop_id"], {}).get("name") or o["shop_id"],
            o["pic_name"], "",                                   # 購入者名は出さない
            fmt_num(o["goods_amount"]), fmt_num(o["tax_amount"]), fmt_num(o["delivery_fee_amount"]),
            fmt_num(o["charge_amount"]), fmt_num(o["other_amount"]), fmt_num(o["point_amount"]),
            fmt_num(o["total_amount"]),
            "", "", "",                                          # 送り先名・〒・住所は出さない
            o["delivery_name"], o["payment_name"],
            "", "",                                              # 発送伝票番号・備考は出さない
            fmt_important(o["important"]), o["important_pic"], o["tag"],
        ])
    return out


def to_bytes(rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADER)
    w.writerows(rows)
    return buf.getvalue().encode("cp932", errors="replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="受注日 YYYY-MM-DD（省略時は前日）")
    ap.add_argument("--out", default=os.environ.get("DAILY_ORDERS_OUT", "out"), help="出力フォルダ")
    a = ap.parse_args()
    day = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(JST).date() - dt.timedelta(days=1)
    orders = fetch_orders(day, day)
    rows = rows_for(orders, shop_names())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"ne_orders_{day:%Y%m%d}.csv"
    path.write_bytes(to_bytes(rows))
    # 金額・件数は出さない（公開リポジトリのログに残るため）
    print(f"作成しました：{path.name}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"file={path}\nday={day}\n")


if __name__ == "__main__":
    main()
