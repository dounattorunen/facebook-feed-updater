"""ダッシュボードの下調べ（結果は暗号化してから外に出す。ログには何も出さない）"""
import collections
import datetime as dt

from ne_common import api
from ne_common.orders import fetch_order_rows


def tryep(ep, fields, cond=None, show=5):
    try:
        js = api.call(ep, {"fields": ",".join(fields), "limit": "10", **(cond or {})})
        print("OK", ep, "count:", js.get("count"))
        for r in (js.get("data") or [])[:show]:
            print("   ", r)
    except Exception as e:
        print("NG", ep, e)


VAR = ["goods_page_goods_code", "goods_page_v_horizontal_name", "goods_page_v_horizontal_value",
       "goods_page_v_vertical_name", "goods_page_v_vertical_value", "goods_page_v_display_order"]
for ep in ["/api_v1_master_goodspagevariation/search", "/api_v1_master_pagebasevariationoroption/search",
           "/api_v1_master_goods_page_variation/search", "/api_v1_master_pagebase_variation/search"]:
    tryep(ep, VAR, {"goods_page_goods_code-eq": "474281"})
tryep("/api_v1_master_stock/search", ["stock_goods_id", "stock_quantity", "stock_free_quantity"],
      {"stock_goods_id-like": "474281%"})
tryep("/api_v1_master_goods/search", ["goods_id", "goods_name", "goods_representation_id", "goods_model_number"],
      {"goods_id-like": "474281%"})

start, end = dt.date(2025, 11, 1), dt.date.today() - dt.timedelta(days=1)
rows = fetch_order_rows(None, start, end, extra=["goods_name", "subtotal", "display_price", "representation_id",
                                                  "goods_tag"])
print("rows", len(rows), "orders", len({r["order_id"] for r in rows}), "first", min(r["order_date"] for r in rows)[:10])
print("rows/month", sorted(collections.Counter(r["order_date"][:7] for r in rows).items()))
print("shops", sorted(collections.Counter(r["shop_id"] for r in rows).items(), key=lambda x: int(x[0])))
print("samples", [(r["goods_id"], r["representation_id"], r["model_number"], r["goods_tag"]) for r in rows[:15]])
d = [r for r in rows if r["order_date"][:10] == "2026-12-09"]
print("12/09 orders", len({r["order_id"] for r in d}), "subtotal", sum(r["subtotal"] for r in d))
