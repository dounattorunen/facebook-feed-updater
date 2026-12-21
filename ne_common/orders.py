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


# ── 受注伝票（1伝票1行）──────────────────────────────
# 返す項目（キー: API の項目名）。購入者・送り先・備考・ピッキング指示・発送伝票番号などは一切取得しない
ORDER_FIELDS = {
    "order_id": "receive_order_id",                                            # 伝票番号
    "order_date": "receive_order_date",                                        # 受注日
    "send_date": "receive_order_send_date",                                    # 出荷確定日
    "statement_instruct_date": "receive_order_statement_delivery_instruct_printing_date",  # 納品書印刷指示日
    "statement_print_date": "receive_order_statement_delivery_printing_date",  # 納品書発行日
    "status": "receive_order_order_status_name",                               # 受注状態名
    "shop_order_no": "receive_order_shop_cut_form_id",                         # 受注番号（店舗の注文番号）
    "shop_id": "receive_order_shop_id",                                        # 店舗ID
    "pic_name": "receive_order_pic_name",                                      # 受注担当者名（社内の担当者）
    "goods_amount": "receive_order_goods_amount",                              # 商品計
    "tax_amount": "receive_order_tax_amount",                                  # 税金
    "delivery_fee_amount": "receive_order_delivery_fee_amount",                # 発送代
    "charge_amount": "receive_order_charge_amount",                            # 手数料
    "other_amount": "receive_order_other_amount",                              # 他費用
    "point_amount": "receive_order_point_amount",                              # ポイント数
    "total_amount": "receive_order_total_amount",                              # 総合計
    "delivery_name": "receive_order_delivery_name",                            # 発送方法名
    "payment_name": "receive_order_payment_method_name",                       # 支払名
    "important": "receive_order_important_check_id",                           # 重要チェック（1:重要）
    "important_pic": "receive_order_important_check_pic_name",                 # 重要チェック担当者名（社内）
    "tag": "receive_order_gruoping_tag",                                       # 受注分類タグ
    "cancel_type": "receive_order_cancel_type_id",                             # 受注キャンセル区分（0=有効）
}
ORDER_NUM = {"goods_amount", "tax_amount", "delivery_fee_amount", "charge_amount", "other_amount",
             "point_amount", "total_amount"}


def fetch_orders(start, end, shop_ids=None, include_cancelled=False, by="order", status_ids=None):
    """受注伝票（1伝票1行）を返す。日付で絞り込み、伝票番号の順に並べる。

    start/end: 期間（datetime.date か 'YYYY-MM-DD'。end を含む）
    by       : "order" なら受注日、"send" なら出荷確定日で絞り込む
    status_ids: 受注状態区分のリスト（例 ["50"] = 出荷確定済）。None なら絞らない
    shop_ids : 店舗IDのリスト。None なら全店舗
    include_cancelled: False なら 受注キャンセル区分=0（有効な受注）だけ

    戻り値: [{"order_id": "185632", "order_date": "2026-12-14 21:09:00", "shop_id": "1",
              "goods_amount": 14000, ..., "total_amount": 14696, "status": "納品書印刷待ち", ...}, ...]
    金額は int。個人情報の項目は含まない。
    """
    start = dt.date.fromisoformat(str(start)[:10])
    end = dt.date.fromisoformat(str(end)[:10])
    f = "receive_order_send_date" if by == "send" else "receive_order_date"
    cond = {f + "-gte": f"{start} 00:00:00",
            f + "-lt": f"{end + dt.timedelta(days=1)} 00:00:00"}
    if not include_cancelled:
        cond["receive_order_cancel_type_id-eq"] = "0"
    if shop_ids:
        cond["receive_order_shop_id-in"] = ",".join(str(s) for s in shop_ids)
    if status_ids:
        cond["receive_order_order_status_id-in"] = ",".join(str(s) for s in status_ids)
    raw = api.search_all("/api_v1_receiveorder_base/search", list(ORDER_FIELDS.values()), cond)
    out = []
    for r in raw:
        row = {}
        for k, f in ORDER_FIELDS.items():
            v = r.get(f)
            if k in ORDER_NUM:
                try:
                    v = int(round(float(v)))
                except (TypeError, ValueError):
                    v = 0
            else:
                v = "" if v is None else str(v)
            row[k] = v
        out.append(row)
    out.sort(key=lambda x: int(x["order_id"] or 0))
    return out


def shop_names():
    """店舗ID → {"name": 店舗名, "abbr": 店舗略名, "deleted": 削除済みか}"""
    raw = api.search_all("/api_v1_master_shop/search",
                         ["shop_id", "shop_name", "shop_abbreviated_name", "shop_deleted_flag"])
    return {str(r["shop_id"]): {"name": r.get("shop_name") or "", "abbr": r.get("shop_abbreviated_name") or "",
                                "deleted": str(r.get("shop_deleted_flag") or "0") == "1"}
            for r in raw}
