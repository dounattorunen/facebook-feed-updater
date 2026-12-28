"""売上ダッシュボードの「サイト分析」用データ（ga.json）を作る

- GA4 Data API（プロパティ 262596083 = www.bath-ec.com）から取得する
- 認証はサービスアカウント（環境変数 GA4_SA_KEY に鍵の JSON をそのまま入れる）
- 画面で期間を自由に選べるよう、どの表も「日別」で持つ（期間の合計は画面で足す）
  - 全体の日別：2年前の12月1日から（前年同期と比べるため。売上ダッシュボードと同じ）
  - 参照元・チャネル・デバイス・イベント・検索語・LINE ID連携：約13か月（DETAIL_DAYS）
  - ランディングページ・商品：約6か月（HEAVY_DAYS。行数が多いため上位だけ）
- ユーザー数は日別を足すと重なって数えてしまうので持たない（セッション・表示回数で見る）
- 売上の正はネクストエンジン（data.json）。GA の売上・購入数は「GA計測値」として別に扱う
- 個人情報は取得しない。このリポジトリは公開なので、数字・件数はログに出さない

形式（容量を抑えるため配列で持つ。d = from からの日数）
  daily : [d, セッション, エンゲージ, 購入, 売上, カート投入, 購入手続き, 新規ユーザー]
  src   : [d, 参照元/メディア/キャンペーン の番号, セッション, エンゲージ, 購入, 売上]   名前は dict.src
  ch    : [d, チャネル番号, セッション, 購入, 売上]                                    名前は dict.ch
  dev   : [d, デバイス番号, セッション, 購入, 売上]                                    名前は dict.dev
  lp    : [d, ランディング番号, セッション, エンゲージ, 購入, 売上]                     名前は dict.lp
  item  : [d, 商品番号, 閲覧, 購入点数, 売上]                                        dict.item = [[ID, 名前]]
  ev    : [d, イベント番号, 回数]                                                    名前は dict.ev
  nores : [d, 検索語番号, 回数]（0件ヒットの検索）                                     名前は dict.q
  line  : [d, ページ番号, セッション, 表示回数]（LINE ID連携の3ページ）                  名前は dict.line
  lineitem : [d, 参照元/メディア/キャンペーン の番号（dict.src と共通）, 商品番号（dict.li）, 購入点数, 売上]
  lineview : [参照元/メディア/キャンペーン の番号, 商品番号（dict.li）, 閲覧, カート投入, 購入点数, 売上]
             参照元が line のセッションで見られた商品。直近60日の合計（日付なし）。LINEタブの配信ごとの表で使う
  funnel : [d, デバイス番号（dict.dev と共通）, 段階番号（dict.step）, その段階のイベントがあったセッション数]
           段階は view_item（商品を見た）→ add_to_cart（カートに入れた）→ view_cart（カートを見た）→ purchase（購入）
  itematc : [d, 商品番号（dict.item と共通）, カートに入れた点数]
  notes  : [[開始日, 終了日, タイトル, 説明]]  GA4 の「メモ」（管理 > メモ）。施策の記録としてグラフに重ねる
  rcmd   : [d, デバイス番号（dict.dev と共通）, 枠の番号（dict.rc）, クリック数, クリックのあったセッション数]
           FutureRecommend2 のおすすめ枠のクリック（イベント click、event_category = rcmdjp、event_label = 枠のテンプレート名）
  rcmdcv : [d, 種類（0 = おすすめを押した人、1 = 商品を見た人）, 1段目の人数, 1時間以内に購入まで進んだ人数]
           GA4 のファネル（日別）。日をまたいで足すと同じ人が重なる（延べ人数）
  slash_yday : [[ページパス, 表示回数]]  前日に初めて表示された（前の28日間には無かった）、末尾が「/」の商品・カテゴリURL（朝のお知らせ用）
             LINE（参照元 line）から来たセッションで売れた商品。月ごとのLINE配信実績の共有用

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
    DateRange, Dimension, Filter, FilterExpression, FilterExpressionList, Metric, OrderBy, RunReportRequest,
)
from google.oauth2 import service_account
from google.protobuf import duration_pb2

PROPERTY = "properties/262596083"
JST = ZoneInfo("Asia/Tokyo")
DETAIL_DAYS = 400
HEAVY_DAYS = 184
TOP_LP = 150
TOP_ITEM = 400
LINE_PAGES = ["/fs/bath/LineIdLink.html", "/fs/bath/LineIdLinkLogin.html", "/fs/bath/LineIdLinkComplete.html"]
PAGE = 100000


def client():
    info = json.loads(os.environ["GA4_SA_KEY"])
    cred = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    return BetaAnalyticsDataClient(credentials=cred)


def run(c, dims, mets, start, end, flt=None, order_metric=None, limit=None):
    """行をすべて取る（limit を指定したときは上位だけ）"""
    out, offset = [], 0
    while True:
        req = RunReportRequest(
            property=PROPERTY,
            dimensions=[Dimension(name=d) for d in dims],
            metrics=[Metric(name=m) for m in mets],
            date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
            dimension_filter=flt,
            limit=min(limit or PAGE, PAGE),
            offset=offset,
            order_bys=[OrderBy(metric=OrderBy.MetricOrderBy(metric_name=order_metric), desc=True)] if order_metric else None,
        )
        res = c.run_report(req)
        for r in res.rows:
            row = [v.value for v in r.dimension_values]
            for v in r.metric_values:
                x = float(v.value or 0)
                row.append(int(x) if x.is_integer() else round(x, 2))
            out.append(row)
        offset += len(res.rows)
        if limit or not res.rows or offset >= res.row_count:
            return out


def in_list(field, values):
    return FilterExpression(filter=Filter(field_name=field, in_list_filter=Filter.InListFilter(values=values)))


def eq(field, value):
    return FilterExpression(filter=Filter(field_name=field, string_filter=Filter.StringFilter(value=value)))


class Dic:
    """名前 → 番号（ga.json の dict に入れる）"""
    def __init__(self):
        self.names, self.idx = [], {}

    def __call__(self, name):
        if name not in self.idx:
            self.idx[name] = len(self.names)
            self.names.append(name)
        return self.idx[name]


def build():
    c = client()
    today = dt.datetime.now(JST).date()
    end = today - dt.timedelta(days=1)                       # 前日まで（当日は途中なので入れない）
    start = dt.date(today.year - 2, 12, 1)                  # 2年前の12月1日から
    det = max(start, end - dt.timedelta(days=DETAIL_DAYS - 1))
    hvy = max(start, end - dt.timedelta(days=HEAVY_DAYS - 1))
    di = lambda s: (dt.date(int(s[:4]), int(s[4:6]), int(s[6:])) - start).days   # noqa: E731

    data = {"v": 2, "generated_at": dt.datetime.now(JST).isoformat(timespec="minutes"), "property": PROPERTY,
            "range": {"from": str(start), "detail_from": str(det), "heavy_from": str(hvy), "to": str(end)},
            "note": "GAの売上・購入数はGAの計測値（ネクストエンジンの売上とは一致しない）"}
    dic = {k: Dic() for k in ["src", "ch", "dev", "lp", "ev", "q", "line", "li", "step", "rc"]}

    # 全体の日別
    data["daily"] = sorted([di(r[0])] + r[1:] for r in run(
        c, ["date"], ["sessions", "engagedSessions", "ecommercePurchases", "purchaseRevenue", "addToCarts",
                      "checkouts", "newUsers"], start, end))

    # 参照元/メディア/キャンペーン（日別）
    data["src"] = [[di(r[0]), dic["src"](f"{r[1]} / {r[2]} / {r[3]}")] + r[4:] for r in run(
        c, ["date", "sessionSource", "sessionMedium", "sessionCampaignName"],
        ["sessions", "engagedSessions", "ecommercePurchases", "purchaseRevenue"], det, end)]

    # チャネル・デバイス（日別）
    data["ch"] = [[di(r[0]), dic["ch"](r[1])] + r[2:] for r in run(
        c, ["date", "sessionDefaultChannelGroup"], ["sessions", "ecommercePurchases", "purchaseRevenue"], det, end)]
    data["dev"] = [[di(r[0]), dic["dev"](r[1])] + r[2:] for r in run(
        c, ["date", "deviceCategory"], ["sessions", "ecommercePurchases", "purchaseRevenue"], det, end)]

    # ランディングページ（6か月の上位だけ、日別）
    top_lp = [r[0] for r in run(c, ["landingPage"], ["sessions"], hvy, end, order_metric="sessions", limit=TOP_LP)]
    data["lp"] = [[di(r[0]), dic["lp"](r[1])] + r[2:] for r in run(
        c, ["date", "landingPage"], ["sessions", "engagedSessions", "ecommercePurchases", "purchaseRevenue"],
        hvy, end, flt=in_list("landingPage", top_lp))]

    # 商品（商品ID単位。6か月の閲覧上位だけ、日別。名前はセール文言で分かれるので最初に出たものを使う）
    top_items = run(c, ["itemId", "itemName"], ["itemsViewed"], hvy, end, order_metric="itemsViewed",
                    limit=TOP_ITEM * 3)
    names, ids = {}, []
    for r in top_items:
        if r[0] not in names:
            names[r[0]] = r[1]
            ids.append(r[0])
    ids = ids[:TOP_ITEM]
    item_idx = {k: i for i, k in enumerate(ids)}
    agg = {}
    for r in run(c, ["date", "itemId"], ["itemsViewed", "itemsPurchased", "itemRevenue"], hvy, end,
                 flt=in_list("itemId", ids)):
        key = (di(r[0]), item_idx[r[1]])
        a = agg.setdefault(key, [0, 0, 0])
        for i in range(3):
            a[i] += r[2 + i]
    data["item"] = [[k[0], k[1]] + v for k, v in sorted(agg.items())]
    data_item_names = [[k, names[k]] for k in ids]

    # 商品ごとのカート投入（add_to_cart は 2026-12-18 から計測）
    agg = {}
    for r in run(c, ["date", "itemId"], ["itemsAddedToCart"], hvy, end, flt=in_list("itemId", ids)):
        if r[2]:
            key = (di(r[0]), item_idx[r[1]])
            agg[key] = agg.get(key, 0) + r[2]
    data["itematc"] = [[k[0], k[1], v] for k, v in sorted(agg.items())]

    # 購入までの流れ（その段階のイベントがあったセッション数。デバイス別・日別）
    for st in ["view_item", "add_to_cart", "view_cart", "purchase"]:
        dic["step"](st)
    data["funnel"] = [[di(r[0]), dic["dev"](r[1]), dic["step"](r[2]), r[3]] for r in run(
        c, ["date", "deviceCategory", "eventName"], ["sessions"], det, end,
        flt=in_list("eventName", ["view_item", "add_to_cart", "view_cart", "purchase"]))]

    # イベント（日別）
    data["ev"] = [[di(r[0]), dic["ev"](r[1])] + r[2:] for r in run(
        c, ["date", "eventName"], ["eventCount"], det, end)]

    # サイト内検索で0件だった語句（日別）
    data["nores"] = [[di(r[0]), dic["q"](r[1])] + r[2:] for r in run(
        c, ["date", "searchTerm"], ["eventCount"], det, end, flt=eq("eventName", "search_no_results"))]

    # LINE ID連携の3ページ（日別。ユーザー数は足せないのでセッションと表示回数）
    data["line"] = [[di(r[0]), dic["line"](r[1])] + r[2:] for r in run(
        c, ["date", "pagePath"], ["sessions", "screenPageViews"], det, end, flt=in_list("pagePath", LINE_PAGES))]

    # LINE配信ごとに売れた商品（参照元が line のセッションだけ。商品名はセール文言を含むので画面で整える）
    li_names = {}
    rows = run(c, ["date", "sessionSource", "sessionMedium", "sessionCampaignName", "itemId", "itemName"],
               ["itemsPurchased", "itemRevenue"], det, end, flt=eq("sessionSource", "line"))
    data["lineitem"] = []
    for r in rows:
        if not r[6] and not r[7]:
            continue
        li_names.setdefault(r[4], r[5])
        data["lineitem"].append([di(r[0]), dic["src"](f"{r[1]} / {r[2]} / {r[3]}"), dic["li"](r[4]), r[6], r[7]])

    # LINEから来たセッションで「見られた」商品（配信で紹介した商品が売れたかを見る）
    rows = run(c, ["sessionSource", "sessionMedium", "sessionCampaignName", "itemId", "itemName"],
               ["itemsViewed", "itemsAddedToCart", "itemsPurchased", "itemRevenue"],
               end - dt.timedelta(days=59), end, flt=eq("sessionSource", "line"))
    data["lineview"] = []
    for r in rows:
        if not r[5] and not r[7]:
            continue
        li_names.setdefault(r[3], r[4])
        data["lineview"].append([dic["src"](f"{r[0]} / {r[1]} / {r[2]}"), dic["li"](r[3])] + r[5:9])

    # FutureRecommend2 のおすすめ枠（取れなくても他の表は出す）
    try:
        data["rcmd"] = [[di(r[0]), dic["dev"](r[1]), dic["rc"](r[2])] + r[3:] for r in run(
            c, ["date", "deviceCategory", "customEvent:event_label"], ["eventCount", "sessions"], det, end,
            flt=FilterExpression(and_group=FilterExpressionList(expressions=[
                eq("eventName", "click"), eq("customEvent:event_category", "rcmdjp")])))]
    except Exception:
        data["rcmd"] = None
    data["rcmdcv"] = rcmd_cv(det, end, di)

    # 期間を選べない参考情報（直近28日）
    cur_s = end - dt.timedelta(days=27)
    data["key_events"] = run(c, ["eventName"], ["keyEvents"], cur_s, end, order_metric="keyEvents")
    data["pages28"] = run(c, ["pagePath"], ["screenPageViews"], cur_s, end, order_metric="screenPageViews",
                          limit=500)
    rx = FilterExpression(filter=Filter(field_name="pagePath", string_filter=Filter.StringFilter(
        match_type=Filter.StringFilter.MatchType.FULL_REGEXP, value=r"/fs/bath/(c/)?[^/]+/")))
    seen = {r[0] for r in run(c, ["pagePath"], ["screenPageViews"], end - dt.timedelta(days=28),
                              end - dt.timedelta(days=1), flt=rx, limit=1000)}
    data["slash_yday"] = [r for r in run(c, ["pagePath"], ["screenPageViews"], end, end, flt=rx, limit=200)
                          if r[0] != "/fs/bath/c/" and r[0] not in seen]

    data["notes"] = notes(start, end)
    data["dict"] = {k: v.names for k, v in dic.items()}
    data["dict"]["item"] = data_item_names
    data["dict"]["li"] = [[k, li_names.get(k, "")] for k in dic["li"].names]
    return data


def rcmd_cv(start, end, di):
    """おすすめを押した人・商品を見た人のうち、1時間以内に購入まで進んだ人数（日別。GA4 のファネル）
    読めなくてもダッシュボードは動くので、失敗したら None にする"""
    try:
        from google.analytics.data_v1alpha import AlphaAnalyticsDataClient
        from google.analytics.data_v1alpha import types as A
        info = json.loads(os.environ["GA4_SA_KEY"])
        cred = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
        ac = AlphaAnalyticsDataClient(credentials=cred)

        def step(name, ev, cat=None, within=None):
            pf = A.FunnelParameterFilterExpression(funnel_parameter_filter=A.FunnelParameterFilter(
                event_parameter_name="event_category", string_filter=A.StringFilter(value=cat))) if cat else None
            st = A.FunnelStep(name=name, filter_expression=A.FunnelFilterExpression(
                funnel_event_filter=A.FunnelEventFilter(event_name=ev, funnel_parameter_filter_expression=pf)))
            if within:
                st.within_duration_from_prior_step = duration_pb2.Duration(seconds=within)
            return st

        out = []
        for kind, first in enumerate([step("first", "click", "rcmdjp"), step("first", "view_item")]):
            res = ac.run_funnel_report(A.RunFunnelReportRequest(
                property=PROPERTY, date_ranges=[A.DateRange(start_date=str(start), end_date=str(end))],
                funnel=A.Funnel(is_open_funnel=False, steps=[first, step("buy", "purchase", within=3600)]),
                funnel_visualization_type=A.RunFunnelReportRequest.FunnelVisualizationType.TRENDED_FUNNEL))
            hd = [h.name for h in res.funnel_visualization.dimension_headers]
            i_step, i_date = hd.index("funnelStepName"), hd.index("date")
            day = {}
            for r in res.funnel_visualization.rows:
                dv = [v.value for v in r.dimension_values]
                if not dv[i_date].isdigit():
                    continue
                n = int(float(r.metric_values[0].value or 0))
                o = day.setdefault(dv[i_date], [0, 0])
                o[0 if dv[i_step].startswith("1") else 1] += n
            out += [[di(d), kind, v[0], v[1]] for d, v in sorted(day.items())]
        return out
    except Exception:
        return None


def notes(start, end):
    """GA4 の「メモ」を読む（Admin API）。読めなくてもダッシュボードは動くので、失敗したら空にする"""
    try:
        from google.auth.transport.requests import AuthorizedSession
        info = json.loads(os.environ["GA4_SA_KEY"])
        cred = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
        ses = AuthorizedSession(cred)
        url = f"https://analyticsadmin.googleapis.com/v1alpha/{PROPERTY}/reportingDataAnnotations"
        out, token = [], ""
        for _ in range(20):
            res = ses.get(url, params={"pageSize": 200, "pageToken": token}, timeout=30)
            res.raise_for_status()
            j = res.json()
            for a in j.get("reportingDataAnnotations", []):
                if a.get("systemGenerated"):
                    continue
                if a.get("annotationDate"):
                    d = a["annotationDate"]
                    s = e = f'{d["year"]:04d}-{d["month"]:02d}-{d["day"]:02d}'
                else:
                    r = a.get("annotationDateRange") or {}
                    sd, ed = r.get("startDate") or {}, r.get("endDate") or {}
                    if not sd:
                        continue
                    s = f'{sd["year"]:04d}-{sd["month"]:02d}-{sd["day"]:02d}'
                    e = f'{ed["year"]:04d}-{ed["month"]:02d}-{ed["day"]:02d}' if ed else s
                if e < str(start) or s > str(end):
                    continue
                out.append([s, e, a.get("title", ""), a.get("description", "")])
            token = j.get("nextPageToken", "")
            if not token:
                break
        return sorted(out)
    except Exception:
        return None     # None = 読めなかった（[] = メモがない）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = build()
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("ga.json を作りました")      # 数字・件数はログに出さない（公開リポジトリのため）


if __name__ == "__main__":
    sys.exit(main())
