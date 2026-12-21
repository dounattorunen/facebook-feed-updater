"""送っていない日の受注一覧CSVを作って送る（GitHub Actions から実行）

- 日付の指定なし：直近 LOOKBACK 日（昨日まで）のうち、sent_days.txt に無い日を古い順にすべて送る。
  予約実行が日付をまたいで遅れても、送り漏れが出ないようにするため。
- 日付の指定あり：その日を送り直す（送信済みでも送る）。
送った日付は sent_days.txt に追記する（日付だけ。中身・金額は残さない）。
"""
import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
SENT = HERE / "sent_days.txt"
LOOKBACK = 3
JST = ZoneInfo("Asia/Tokyo")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="受注日 YYYY-MM-DD（送り直し用）")
    ap.add_argument("--out", default="/tmp/daily_orders")
    a = ap.parse_args()
    sent = set(SENT.read_text().split()) if SENT.exists() else set()
    if a.date:
        days = [dt.date.fromisoformat(a.date)]
    else:
        today = dt.datetime.now(JST).date()
        days = [today - dt.timedelta(days=i) for i in range(LOOKBACK, 0, -1)]
        days = [d for d in days if str(d) not in sent]
    if not days:
        print("送っていない日はありません")
        return
    # 朝の早い回（6時より前）で送れなかったときは、失敗にせず次の回（6:40）に任せる。
    # GitHub の実行環境のIPがメールサーバー側の迷惑メール対策の一覧に載っていて断られることがあるため。
    # 6時以降の回・手動での送り直しで送れなかったときは、失敗として GitHub から通知が届く。
    early = not a.date and dt.datetime.now(JST).hour < 6
    for d in days:
        subprocess.run([sys.executable, str(HERE / "build_csv.py"), "--date", str(d), "--out", a.out], check=True)
        # 出荷ベースの売上（その月の1日〜d）。作れなかったときは受注一覧だけ送る
        extra = [f"{a.out}/ne_ship_{k}_{d:%Y%m%d}.csv" for k in ("goods", "point", "other")]
        if subprocess.run([sys.executable, str(HERE / "build_shipping_csv.py"), "--date", str(d), "--out", a.out]).returncode:
            extra = []
        r = subprocess.run([sys.executable, str(HERE / "send_mail.py"), f"{a.out}/ne_orders_{d:%Y%m%d}.csv",
                            "--day", str(d), "--extra", *extra])
        if r.returncode != 0:
            if early:
                print(f"{d} 分は送れなかったので、次の回で送ります")
                return
            sys.exit(r.returncode)
        sent.add(str(d))
        SENT.write_text("\n".join(sorted(sent)[-60:]) + "\n")


if __name__ == "__main__":
    main()
