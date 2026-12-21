"""作った受注一覧CSVをメールに添付して送る（GitHub Actions から実行）

必要な Secrets（村上さんが GitHub の画面で登録）:
  SMTP_HOST, SMTP_PORT（465 なら SSL、587 なら STARTTLS）, SMTP_USER, SMTP_PASSWORD,
  MAIL_FROM（送信元アドレス）, MAIL_TO（送り先。複数はカンマ区切り）
本文に金額は書かない。ログにも宛先・金額は出さない。
"""
import argparse
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--extra", nargs="*", default=[], help="一緒に添付するファイル（出荷ベースのCSVなど）")
    ap.add_argument("--day", required=True, help="受注日 YYYY-MM-DD（件名用）")
    a = ap.parse_args()
    need = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM", "MAIL_TO"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        sys.exit("メール送信の設定（Secrets）が足りません: " + ", ".join(missing))

    path = Path(a.file)
    y, m, d = a.day.split("-")
    msg = EmailMessage()
    msg["Subject"] = f"【受注一覧】{y}/{m}/{d} 分（ネクストエンジン）"
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = os.environ["MAIL_TO"]
    msg.set_content(
        f"{y}年{int(m)}月{int(d)}日の受注一覧CSVを添付します（受注日がこの日・キャンセル以外・全店舗）。\n"
        "ネクストエンジンの受注伝票画面から出力するCSVと同じ28列です。\n"
        "購入者名・送り先・備考などの個人情報の列は空欄にしています。\n\n"
        + (f"あわせて、出荷ベースの売上（{int(m)}月1日〜{int(d)}日の日別・店舗別）を添付します。\n"
           "ネクストエンジンの「売上情報 → 出荷ベース」の商品計分析・ポイント分析・他費用分析のCSVと同じ形です。\n"
           "  ne_ship_goods_… … 商品計／ne_ship_point_… … ポイント／ne_ship_other_… … 他費用\n\n" if a.extra else "")
        +
        "このメールは自動送信です（GitHub Actions：受注一覧CSVの自動送信）。\n"
    )
    for p in [path] + [Path(x) for x in a.extra]:
        msg.add_attachment(p.read_bytes(), maintype="text", subtype="csv", filename=p.name)

    host, port = os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"])
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=60) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.starttls(context=ctx)
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    print(f"送信しました：{path.name}")


if __name__ == "__main__":
    main()
