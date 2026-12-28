"""FutureRecommend2（レコメンド）から、サイトで公開をやめた商品を外すためのCSVを週1回つくってメールで送る。

背景
  FutureRecommend2 の商品データは、商品ページのタグから集めた情報がたまっていくだけで、
  非公開・削除した商品（セール用の枝番の終了など）が「在庫あり」のまま残り、おすすめに出続ける。
  管理画面はreCAPTCHA付きのログインでAPIも無いため、取り込みは人の手で行う（半自動）。

やること（GitHub Actions の FR2 Weekly から実行）
  1. 公開中の商品 = サイトの sitemap.xml の商品URL ＋ facebook_feed.csv の商品
  2. 前回（recommend/fr2_live_items.json）にあって今回ない商品 = 公開をやめた商品
  3. その商品だけを「在庫0」にしたCSV（FutureRecommend2 の pc-items と同じ列）を作り、メールに添付して送る
     在庫0の商品は、閲覧履歴以外（おすすめ・ランキング・新着・ピックアップ）に表示されない仕様。
     公開中の商品には触れない（公開中の商品の情報は、ページのタグが毎回上書きするため）。
  4. 今回の公開中の商品を recommend/fr2_live_items.json に残す（ワークフローがコミット）
  初回（前回の記録がない）は記録だけしてメールは送らない。

終了コード：0=正常（送った／送るものなし）／1=失敗（記録は更新しない）
"""
import csv
import io
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "fr2_live_items.json")
FEED = os.path.join(HERE, "..", "facebook_feed.csv")
SITEMAP_URL = "https://www.bath-ec.com/sitemap.xml"
ITEM_URL = re.compile(r"^https://www\.bath-ec\.com/fs/bath/([0-9A-Za-z][0-9A-Za-z\-]*)$")
FR2_COLUMNS = ["code", "name", "price", "url", "image", "category", "stock", "release_date",
               "price_before_tax", "tax", "memberprice", "memberprice_before_tax", "memberprice_tax", "point"]
MIN_LIVE = 100                 # 公開中の商品がこれより少なければ、取得の失敗とみなして何もしない
MAX_REMOVED = 80               # 1週間で消えた商品がこれより多ければ異常とみなし、送らずに止める
TODAY = datetime.now(ZoneInfo("Asia/Tokyo"))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (bath-fr2-weekly)"})
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.read().decode("utf-8", errors="replace")


def current_live_items():
    items = {}
    with open(FEED, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            code = (r.get("id") or "").strip()
            if not code:
                continue
            price = re.match(r"\s*(\d+)", r.get("sale_price") or r.get("price") or "")
            items[code] = {"name": (r.get("title") or code).strip(),
                           "url": (r.get("link") or "").split("?")[0],
                           "price": price.group(1) if price else ""}
    xml = fetch(SITEMAP_URL)
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
        m = ITEM_URL.match(loc)
        if m and m.group(1) not in items:
            items[m.group(1)] = {"name": m.group(1), "url": loc, "price": ""}
    return items


def build_csv(removed, prev):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FR2_COLUMNS, lineterminator="\r\n")
    w.writeheader()
    for code in removed:
        p = prev.get(code, {})
        w.writerow({"code": code, "name": p.get("name") or code, "price": p.get("price", ""),
                    "url": p.get("url") or f"https://www.bath-ec.com/fs/bath/{code}",
                    "stock": "0", "price_before_tax": p.get("price", ""), "tax": "0"})
    return buf.getvalue().encode("utf-8")


def send_mail(removed, prev, attachment, filename):
    need = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM", "ALERT_MAIL_TO"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print("メール送信の設定（Secrets）が足りません: " + ", ".join(missing))
        return False
    lines = [
        f"サイトで公開をやめた商品が {len(removed)} 件ありました。",
        "FutureRecommend2（おすすめ表示）からも外すため、添付のCSVを取り込んでください。",
        "",
        "■ 手順",
        "1. FutureRecommend2 の管理画面 →「アイテム管理」→「CSVアップロード」",
        "2. 添付のCSVをドラッグ＆ドロップ",
        "3.「ファイルに含まれていないアイテムは一時非表示にする」には チェックを入れない で、そのまま実行",
        "4. 10:00〜17:00 なら「データ反映」→「更新」ですぐ反映。それ以外の時間は、その日の夜か翌朝の自動更新で反映されます",
        "",
        "■ 外す商品（在庫0にします）",
    ] + [f"・{c}  {prev.get(c, {}).get('name', '')}".rstrip() for c in removed] + [
        "",
        "※ 公開中の商品には触れません（公開中の商品の情報は、商品ページのタグが自動で更新します）。",
        "（このメールは GitHub Actions の FR2 Weekly から自動で送っています）",
    ]
    msg = EmailMessage()
    msg["Subject"] = f"【レコメンド】公開をやめた商品を外すCSV（{len(removed)}件）"
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = os.environ["ALERT_MAIL_TO"]
    msg.set_content("\n".join(lines))
    msg.add_attachment(attachment, maintype="text", subtype="csv", filename=filename)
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
    except Exception as e:                      # 中身は出さず、種類だけ（このリポジトリは公開）
        print("送れませんでした（" + type(e).__name__ + "）")
        return False
    return True


def main():
    try:
        live = current_live_items()
    except Exception as e:
        print(f"公開中の商品を取得できませんでした（{type(e).__name__}）")
        return 1
    if len(live) < MIN_LIVE:
        print(f"公開中の商品が {len(live)} 件しか取れなかったため、取得の失敗とみなして何もしません")
        return 1
    try:
        prev = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        prev = None

    if prev is None:
        print(f"初回のため、公開中の商品 {len(live)} 件を記録しました（メールは送りません）")
    else:
        removed = sorted(set(prev) - set(live))
        print(f"公開中 {len(live)} 件／前回 {len(prev)} 件／公開をやめた商品 {len(removed)} 件 {removed}")
        if len(removed) > MAX_REMOVED:
            print(f"::warning title=FR2 Weekly::公開をやめた商品が {len(removed)} 件と多すぎるため、異常とみなして送っていません")
            return 1
        if removed:
            name = f"fr2-hide-{TODAY:%Y%m%d}.csv"
            if not send_mail(removed, prev, build_csv(removed, prev), name):
                print("::warning title=FR2 Weekly::メールを送れなかったため、記録は更新していません（次回もう一度送ります）")
                return 1
            print("メールを送りました")
    json.dump(dict(sorted(live.items())), open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
