"""Pinterest 流入の実績レポート（GA4）を作り、村上さんにメールで送る（GitHub Actions から手動実行）

広告の道筋を決める前の「基準の数字」を取るためのもの。読むだけで、ほかのファイルには触らない。
  - 参照元（sessionSource）に pinterest を含むセッションを対象にする（pinterest.com / jp.pinterest.com などの表記違いも含む）
  - 期間：直近 MONTHS か月（既定13）。月別の表では前年同月と比べられる
  - 表（CSVで添付）：
      1_monthly      月別の セッション・エンゲージ・カート投入・購入・売上・新規ユーザー
      2_sources      参照元の表記ごと（表記ゆれの確認）と、他の主な参照元との比較（上位）
      3_campaigns    参照元/メディア/キャンペーン別（RSS・CSVピン・広告の切り分け）
      4_landing      ランディングページ別
      5_items        商品別（閲覧・カート投入・購入点数・売上）
      6_device       デバイス別
  - 個人情報は取得しない。このリポジトリは公開なので、数字・件数はログに出さず、メールにだけ書く
  - 認証：環境変数 GA4_SA_KEY。送信：SMTP_* / MAIL_FROM / ALERT_MAIL_TO（朝のお知らせと同じ）
終了コード：0=送った／1=失敗
"""
import csv
import datetime as dt
import io
import json
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange, Dimension, Filter, FilterExpression, Metric, OrderBy, RunReportRequest,
)
from google.oauth2 import service_account

PROPERTY = "properties/262596083"      # www.bath-ec.com
JST = ZoneInfo("Asia/Tokyo")
MONTHS = int(os.environ.get("REPORT_MONTHS") or 13)
PAGE = 100000
SESSION_METRICS = ["sessions", "engagedSessions", "addToCarts", "ecommercePurchases", "purchaseRevenue", "newUsers"]
SESSION_HEAD = ["セッション", "エンゲージ", "カート投入", "購入", "GA計測の売上", "新規ユーザー"]


def client():
    info = json.loads(os.environ["GA4_SA_KEY"])
    cred = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    return BetaAnalyticsDataClient(credentials=cred)


def pinterest_filter():
    return FilterExpression(filter=Filter(
        field_name="sessionSource",
        string_filter=Filter.StringFilter(value="pinterest", match_type=Filter.StringFilter.MatchType.CONTAINS,
                                          case_sensitive=False)))


def run(c, dims, mets, start, end, flt=None, order_metric=None, limit=None):
    req = RunReportRequest(
        property=PROPERTY,
        dimensions=[Dimension(name=d) for d in dims],
        metrics=[Metric(name=m) for m in mets],
        date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
        dimension_filter=flt,
        limit=limit or PAGE,
        order_bys=[OrderBy(metric=OrderBy.MetricOrderBy(metric_name=order_metric), desc=True)] if order_metric else None,
    )
    out = []
    for r in c.run_report(req).rows:
        row = [v.value for v in r.dimension_values]
        for v in r.metric_values:
            x = float(v.value or 0)
            row.append(int(x) if x.is_integer() else round(x, 2))
        out.append(row)
    return out


def to_csv(head, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def build(c, start, end):
    f = pinterest_filter()
    files = {}
    rows = run(c, ["yearMonth"], SESSION_METRICS, start, end, f)
    rows.sort(key=lambda r: r[0])
    for r in rows:   # CVR（購入÷セッション、%）を足す
        r.append(round(r[4] / r[1] * 100, 2) if r[1] else 0)
    files["1_monthly.csv"] = to_csv(["年月"] + SESSION_HEAD + ["CVR(%)"], rows)

    rows = run(c, ["sessionSource"], SESSION_METRICS, start, end, order_metric="sessions", limit=30)
    files["2_sources.csv"] = to_csv(["参照元"] + SESSION_HEAD, rows)

    rows = run(c, ["sessionSource", "sessionMedium", "sessionCampaignName"], SESSION_METRICS, start, end, f,
               order_metric="sessions", limit=200)
    files["3_campaigns.csv"] = to_csv(["参照元", "メディア", "キャンペーン"] + SESSION_HEAD, rows)

    rows = run(c, ["landingPagePlusQueryString"], SESSION_METRICS, start, end, f, order_metric="sessions", limit=100)
    files["4_landing.csv"] = to_csv(["ランディングページ"] + SESSION_HEAD, rows)

    rows = run(c, ["itemName"], ["itemsViewed", "itemsAddedToCart", "itemsPurchased", "itemRevenue"], start, end, f,
               order_metric="itemsViewed", limit=300)
    files["5_items.csv"] = to_csv(["商品名", "閲覧", "カート投入", "購入点数", "売上"], rows)

    rows = run(c, ["deviceCategory"], SESSION_METRICS, start, end, f, order_metric="sessions")
    files["6_device.csv"] = to_csv(["デバイス"] + SESSION_HEAD, rows)
    return files


def send(files, start, end):
    need = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM", "ALERT_MAIL_TO"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print("メール送信の設定（Secrets）が足りません: " + ", ".join(missing))
        return 1
    msg = EmailMessage()
    msg["Subject"] = f"Pinterest流入の実績（GA4・{start}〜{end}）"
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = os.environ["ALERT_MAIL_TO"]
    msg.set_content(
        f"GA4から取った、Pinterest（参照元に pinterest を含む）の実績です。期間：{start}〜{end}。\n\n"
        "添付のCSV（Excelで開けます）\n"
        "  1_monthly    月別（前年同月と比べる）\n"
        "  2_sources    参照元の表記ごと／他の主な参照元との比較\n"
        "  3_campaigns  キャンペーン別（RSS・CSVピン・広告の切り分け）\n"
        "  4_landing    ランディングページ別\n"
        "  5_items      商品別（閲覧・カート投入・購入点数・売上）\n"
        "  6_device     デバイス別\n\n"
        "見るときの注意\n"
        "  ・購入が少ないとCVRは数件で大きく動きます。購入数もあわせて見てください\n"
        "  ・売上は「GA計測の売上」です。売上の正はネクストエンジンの数字です\n"
        "  ・2_sources で pinterest の表記ゆれ（pinterest.com / jp.pinterest.com など）を確認してください\n")
    for name, data in files.items():
        msg.add_attachment(data, maintype="text", subtype="csv", filename=name)
    host, port = os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"])
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=60) as s:
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=60) as s:
                s.starttls(context=ctx)
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                s.send_message(msg)
    except Exception as e:                      # 中身は出さず、種類だけ
        print("送れませんでした（" + type(e).__name__ + "）")
        return 1
    print("レポートを送りました")
    return 0


def main():
    end = dt.datetime.now(JST).date() - dt.timedelta(days=1)
    y, m = divmod(end.year * 12 + end.month - 1 - (MONTHS - 1), 12)   # 今月を含めて MONTHS か月前の月初
    start = dt.date(y, m + 1, 1)
    try:
        files = build(client(), start, end)
    except Exception as e:                      # 数字や中身は出さず、種類だけ
        print("GA4から取れませんでした（" + type(e).__name__ + "）")
        return 1
    return send(files, start, end)


if __name__ == "__main__":
    sys.exit(main())
