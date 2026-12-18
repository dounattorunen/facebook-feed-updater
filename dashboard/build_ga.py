"""売上ダッシュボードの「サイト分析」用データ（ga.json）を作る

- GA4 Data API（プロパティ 262596083 = www.bath-ec.com）から取得する
- 認証はサービスアカウント（環境変数 GA4_SA_KEY に鍵の JSON をそのまま入れる）
- 売上の正はネクストエンジン（data.json）。GA の売上・購入数は「GA計測値」として別に扱う
- 個人情報は取得しない。このリポジトリは公開なので、数字はログに出さない

使い方: python dashboard/build_ga.py --out /tmp/site/ga.json
"""
import argparse
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange, Dimension, Filter, FilterExpression, Metric, OrderBy, RunReportRequest,
)
from google.oauth2 import service_account

PROPERTY = "properties/262596083"
JST = ZoneInfo("Asia/Tokyo")
LINE_PAGES = ["/fs/bath/LineIdLink.html", "/fs/bath/LineIdLinkLogin.html", "/fs/bath/LineIdLinkComplete.html"]


def client():
    info = json.loads(os.environ["GA4_SA_KEY"])
    cred = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    return BetaAnalyticsDataClient(credentials=cred)


def run(c, dims, mets, start, end, flt=None, order_metric=None, limit=100000):
    req = RunReportRequest(
        property=PROPERTY,
        dimensions=[Dimension(name=d) for d in dims],
        metrics=[Metric(name=m) for m in mets],
        date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
        dimension_filter=flt,
        limit=limit,
        order_bys=[OrderBy(metric=OrderBy.MetricOrderBy(metric_name=order_metric), desc=True)] if order_metric else None,
    )
    res = c.run_report(req)
    out = []
    for r in res.rows:
        row = {d: v.value for d, v in zip(dims, r.dimension_values)}
        for m, v in zip(mets, r.metric_values):
            x = float(v.value or 0)
            row[m] = int(x) if x.is_integer() else round(x, 2)
        out.append(row)
    return out


def eq(field, value):
    return FilterExpression(filter=Filter(field_name=field, string_filter=Filter.StringFilter(value=value)))


def in_list(field, values):
    return FilterExpression(filter=Filter(field_name=field, in_list_filter=Filter.InListFilter(values=values)))


def fmt_date(rows):
    for r in rows:
        if "date" in r:
            d = r["date"]
            r["date"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return rows


def build():
    c = client()
    today = dt.datetime.now(JST).date()
    end = today - dt.timedelta(days=1)                    # 前日まで（当日は途中なので入れない）
    start_long = dt.date(today.year - 2, 12, 1)          # 売上ダッシュボードと同じく2年前の12月1日から
    start_mid = end - dt.timedelta(days=119)              # 参照元・LINE連携などの日別は120日分
    cur_s, cur_e = end - dt.timedelta(days=27), end       # 直近28日
    prv_s, prv_e = cur_s - dt.timedelta(days=28), cur_s - dt.timedelta(days=1)

    base = ["sessions", "engagedSessions", "totalUsers", "newUsers", "ecommercePurchases", "purchaseRevenue",
            "addToCarts", "checkouts"]

    data = {"generated_at": dt.datetime.now(JST).isoformat(timespec="minutes"),
            "property": PROPERTY,
            "range": {"daily_from": str(start_long), "detail_from": str(start_mid), "to": str(end),
                      "cur": [str(cur_s), str(cur_e)], "prev": [str(prv_s), str(prv_e)]},
            "note": "GAの売上・購入数はGAの計測値（ネクストエンジンの売上とは一致しない）"}

    # 1) 日別の全体
    data["daily"] = fmt_date(run(c, ["date"], base, start_long, end))

    # 1b) 直近28日・前28日の合計（セッション・ユーザーは日別を足すと期間の値とずれるので、期間で取り直す）
    data["period"] = {key: (run(c, [], base, s, e) or [{}])[0]
                      for key, (s, e) in {"cur": (cur_s, cur_e), "prev": (prv_s, prv_e)}.items()}

    # 2) 日別 × デバイス
    data["daily_device"] = fmt_date(run(c, ["date", "deviceCategory"],
                                        ["sessions", "ecommercePurchases", "purchaseRevenue"], start_mid, end))

    # 3) 日別 × チャネル
    data["daily_channel"] = fmt_date(run(c, ["date", "sessionDefaultChannelGroup"],
                                         ["sessions", "ecommercePurchases", "purchaseRevenue"], start_mid, end))

    # 4) 日別 × 参照元/メディア（120日でセッション上位60件だけ。残りは「その他」として日別合計から引けば出る）
    top_src = [r["sessionSourceMedium"] for r in run(c, ["sessionSourceMedium"], ["sessions"], start_mid, end,
                                                       order_metric="sessions", limit=60)]
    data["daily_source"] = fmt_date(run(c, ["date", "sessionSourceMedium"],
                                        ["sessions", "engagedSessions", "ecommercePurchases", "purchaseRevenue"],
                                        start_mid, end, flt=in_list("sessionSourceMedium", top_src)))
    # キャンペーン（LINE配信日など）を見るため、参照元/メディア/キャンペーンを直近28日・前28日で
    for key, (s, e) in {"cur": (cur_s, cur_e), "prev": (prv_s, prv_e)}.items():
        data.setdefault("campaign", {})[key] = run(
            c, ["sessionSource", "sessionMedium", "sessionCampaignName"],
            ["sessions", "engagedSessions", "ecommercePurchases", "purchaseRevenue"], s, e,
            order_metric="sessions", limit=300)

    # 5) ランディングページ（直近28日・前28日、上位300）
    data["landing"] = {}
    for key, (s, e) in {"cur": (cur_s, cur_e), "prev": (prv_s, prv_e)}.items():
        data["landing"][key] = run(c, ["landingPage"],
                                   ["sessions", "engagedSessions", "averageSessionDuration", "ecommercePurchases",
                                    "purchaseRevenue"], s, e, order_metric="sessions", limit=300)

    # 6) LINE ID連携の流れ（日別のユーザー数）
    data["line_idlink"] = fmt_date(run(c, ["date", "pagePath"], ["activeUsers", "screenPageViews"], start_mid, end,
                                       flt=in_list("pagePath", LINE_PAGES)))
    # 完了率は期間のユーザー数で見る（日別のユーザー数を足すと、何日も来た人を重ねて数えてしまう）
    data["line_idlink_period"] = {key: run(c, ["pagePath"], ["activeUsers"], s, e, flt=in_list("pagePath", LINE_PAGES))
                                  for key, (s, e) in {"cur": (cur_s, cur_e), "prev": (prv_s, prv_e)}.items()}
    data["line_idlink_landing_source"] = run(
        c, ["sessionSourceMedium"], ["sessions", "newUsers"], cur_s, cur_e,
        flt=eq("landingPage", "/fs/bath/LineIdLink.html"), order_metric="sessions", limit=30)

    # 7) 商品（商品ID単位。商品名はセール文言で分かれるので ID でまとめる）
    data["items"] = run(c, ["itemId", "itemName"],
                        ["itemsViewed", "itemsAddedToCart", "itemsPurchased", "itemRevenue"], cur_s, cur_e,
                        order_metric="itemsViewed", limit=2000)

    # 8) サイト内検索の語句（0件ヒットの語句を含む）
    srch = run(c, ["searchTerm", "eventName"], ["eventCount"], cur_s, cur_e,
               flt=in_list("eventName", ["view_search_results", "search_no_results"]),
               order_metric="eventCount", limit=500)
    data["search_terms"] = srch

    # 9) イベント一覧（計測漏れ・急な増減の確認用）
    data["events"] = {key: run(c, ["eventName"], ["eventCount", "totalUsers"], s, e, order_metric="eventCount")
                      for key, (s, e) in {"cur": (cur_s, cur_e), "prev": (prv_s, prv_e)}.items()}
    data["key_events"] = run(c, ["eventName"], ["keyEvents"], cur_s, cur_e, order_metric="keyEvents")

    # 10) 重複URLの見張り（末尾スラッシュ違いなど）：ページパス上位500
    data["pages"] = run(c, ["pagePath"], ["screenPageViews", "activeUsers", "userEngagementDuration"], cur_s, cur_e,
                        order_metric="screenPageViews", limit=500)
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = build()
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    # ログには件数だけ出す（数字そのものは出さない）
    print("ga.json:", ", ".join(f"{k}={len(v) if isinstance(v, list) else 'ok'}" for k, v in data.items()))


if __name__ == "__main__":
    sys.exit(main())
