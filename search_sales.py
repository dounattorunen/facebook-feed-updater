"""サイト内検索の売れ筋データ（/search/sales_rank.json）を作る。担当：サイト内検索の会話

本店（bath-ec.com、店舗ID 10）の直近60日の受注明細（セール品も含む）を、商品ページの品番ごとに数えて順位を付ける。
公開する場所に置くので、販売数・金額は載せず、上位100品番の順位だけを書く。
search.js が読み込み、「おすすめ順」の並び・「人気順」・「人気」の印に使う。
"""
import datetime as dt
import json
import os
import sys
from collections import Counter

from ne_common.orders import fetch_order_rows
from ne_common.products import page_id, site_ids

SHOP_IDS = ["10"]   # クロールバリエ本店 = bath-ec.com
DAYS = 60           # 集計期間（昨日までの日数）
TOP_N = 100         # 順位を載せる品番の数
MIN_ROWS = 100      # 明細がこれより少ないときは異常とみなしてファイルを作らない（サイトの古いデータをそのまま残す）
OUT = os.environ.get("SEARCH_SALES_OUT", "sales_rank.json")

JST = dt.timezone(dt.timedelta(hours=9))


def main():
    end = dt.datetime.now(JST).date() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=DAYS - 1)
    rows = fetch_order_rows(shop_ids=SHOP_IDS, start=start, end=end)
    if len(rows) < MIN_ROWS:
        sys.exit(f"明細が {len(rows)} 行しかありません（{start}〜{end}）。sales_rank.json は作りません")
    ids = site_ids()
    cnt = Counter()
    for r in rows:
        k = page_id(r["goods_id"], r["model_number"], ids)
        if k and r["quantity"] > 0:
            cnt[k] += r["quantity"]
    ranked = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N]
    data = {"updated": dt.datetime.now(JST).date().isoformat(), "from": start.isoformat(), "to": end.isoformat(),
            "r": {k: n + 1 for n, (k, _) in enumerate(ranked)}}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"sales_rank.json を作りました：{start}〜{end}、明細 {len(rows)} 行、品番 {len(cnt)}（上位 {len(ranked)} を掲載）")
    print("上位10：" + "、".join(k for k, _ in ranked[:10]))


if __name__ == "__main__":
    main()
