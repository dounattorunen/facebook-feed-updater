"""受注明細の取得（個人情報は取得しない）"""
import datetime as dt

from . import api

# 返す項目（キー: API の項目名）。購入者・送り先・備考・作業者欄などは一切取得しない
BASE = {
    "order_id": "receive_order_row_receive_order_id",   # 伝票番号
    "row_no": "receive_order_row_no",                   # 明細行番号
    "order_date": "receive_order_date",                 # 受注日（'YYYY-MM-DD HH:MM:SS'）
    "shop_id": "receive_order_shop_id",                 # 店舗ID（10 = クロールバリエ本店 = bath-ec.com）
    "goods_id": "receive_order_row_goods_id",           # 商品コード（色・サイズ付き）
    "model_number": "goods_model_number",               # 型番（商品マスタ）
    "quantity": "receive_order_row_quantity",           # 受注数
    "unit_price": "receive_order_row_unit_price",       # 売単価（税抜）
    "_row_cancel": "receive_order_row_cancel_flag",
    "_row_deleted": "receive_order_row_deleted_flag",
    "_order_cancel": "receive_order_cancel_type_id",
}
# 必要なときだけ extra で追加できる項目（個人情報を含まないものだけ）
EXTRA = {
    "goods_name": "receive_order_row_goods_name",       # 受注時の商品名（モールの商品名）
    "subtotal": "receive_order_row_sub_total_price",    # 小計
    "display_price": "goods_display_price",             # 定価（税抜・商品マスタの現在値）
    "selling_price": "goods_selling_price",             # 売価（税抜・商品マスタの現在値）
    "representation_id": "goods_representation_id",     # 代表商品コード
    "goods_tag": "goods_tag",                           # 商品分類タグ（[CV] など）
}
NUM = {"quantity", "unit_price", "subtotal", "display_price", "selling_price"}


def fetch_order_rows(shop_ids=None, start=None, end=None, extra=(), include_cancelled=False):
    """受注明細を返す。

    shop_ids : 店舗IDのリスト（例 ["10"]）。None なら全店舗
    start/end: 受注日の期間（datetime.date か 'YYYY-MM-DD'。end を含む）
    extra    : EXTRA のキー名のリスト（例 ["goods_name", "display_price"]）
    include_cancelled: True なら キャンセル・削除された明細も返す（cancelled=True が付く）

    戻り値: [{"order_id": "185478", "row_no": "1", "order_date": "2026-12-09 10:12:00",
              "shop_id": "10", "goods_id": "474281240dgy", "model_number": "474281",
              "quantity": 1, "unit_price": 11250.0, "cancelled": False, ...extra}, ...]
    """
    start = dt.date.fromisoformat(str(start)[:10])
    end = dt.date.fromisoformat(str(end)[:10])
    unknown = [k for k in extra if k not in EXTRA]
    if unknown:
        raise ValueError(f"extra に指定できない項目: {unknown}（使えるのは {list(EXTRA)}）")
    keys = {**BASE, **{k: EXTRA[k] for k in extra}}
    cond = {"receive_order_date-gte": f"{start} 00:00:00",
            "receive_order_date-lt": f"{end + dt.timedelta(days=1)} 00:00:00"}
    raw = api.search_all("/api_v1_receiveorder_row/search", list(dict.fromkeys(keys.values())), cond)

    shops = {str(s) for s in shop_ids} if shop_ids else None
    out = []
    for r in raw:
        if shops is not None and str(r.get(BASE["shop_id"])) not in shops:
            continue
        cancelled = (str(r.get(BASE["_order_cancel"])) != "0" or str(r.get(BASE["_row_cancel"])) == "1"
                     or str(r.get(BASE["_row_deleted"])) == "1")
        if cancelled and not include_cancelled:
            continue
        row = {}
        for k, f in keys.items():
            if k.startswith("_"):
                continue
            v = r.get(f)
            if k in NUM:
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    v = 0.0
                if k == "quantity":
                    v = int(v)
            else:
                v = "" if v is None else str(v)
            row[k] = v
        row["cancelled"] = cancelled
        out.append(row)
    return out
