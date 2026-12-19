"""サイト分析の「朝のお知らせ」をメールで送る（GitHub Actions から実行）

  python dashboard/send_alert.py /tmp/ga_alert.json

- ga_alert.json（ga_alerts.py が作る）の alert が true のときだけ、subject と body をそのまま送る
- 宛先は ALERT_MAIL_TO（村上さんだけ）。送信の設定は受注一覧メールと同じ SMTP_* / MAIL_FROM
- 本文にはお知らせの中身が入るので、ログには何も出さない（このリポジトリは公開）
終了コード：0=送った／1=送れなかった／3=お知らせなし
"""
import json
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage


def main():
    res = json.load(open(sys.argv[1], encoding="utf-8"))
    if not res.get("alert"):
        print("お知らせはありません")
        return 3
    need = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM", "ALERT_MAIL_TO"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print("メール送信の設定（Secrets）が足りません: " + ", ".join(missing))
        return 1
    msg = EmailMessage()
    msg["Subject"] = res.get("subject") or "サイト分析のお知らせ"
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = os.environ["ALERT_MAIL_TO"]
    msg.set_content(res.get("body") or "")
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
    print("お知らせを送りました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
