"""送っていない日の受注一覧CSVを作って送る（GitHub Actions から実行）

- 日付の指定なし：直近 LOOKBACK 日（昨日まで）のうち、sent_days.txt に無い日を古い順にすべて送る。
  予約実行が日付をまたいで遅れても、送り漏れが出ないようにするため。
- 日付の指定あり：その日を送り直す（送信済みでも送る）。
送った日付は sent_days.txt に追記する（日付だけ。中身・金額は残さない）。
"""
import argparse
import datetime as dt

import jpholiday
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
SENT = HERE / "sent_days.txt"
LOOKBACK = 3
JST = ZoneInfo("Asia/Tokyo")


def is_business_day(d):
    return d.weekday() < 5 and not jpholiday.is_holiday(d)


def is_weekly_send_day(d):
    """週の最初の営業日か（月曜。月曜が祝日なら次の営業日）"""
    if not is_business_day(d):
        return False
    monday = d - dt.timedelta(days=d.weekday())
    return all(not is_business_day(monday + dt.timedelta(days=i)) for i in range(d.weekday()))


def build_shipping(day, out):
    """出荷ベースのCSV（その月の1日〜day）。週の初めに、月をまたいで送り漏れた前月分も足す。作れなかったら []"""
    ends = [day]
    if day.day < 7:                                      # 前回（先週）の送付から月が変わった → 前月の最後までも送る
        ends.insert(0, day.replace(day=1) - dt.timedelta(days=1))
    files = []
    for e in ends:
        if subprocess.run([sys.executable, str(HERE / "build_shipping_csv.py"), "--date", str(e), "--out", out]).returncode:
            return []
        files += [f"{out}/ne_ship_{k}_{e:%Y%m%d}.csv" for k in ("goods", "point", "other")]
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="受注日 YYYY-MM-DD（送り直し用）")
    ap.add_argument("--out", default="/tmp/daily_orders")
    ap.add_argument("--ship", action="store_true", help="曜日に関係なく出荷ベースのCSVも添付する（送り直し用）")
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
        # 出荷ベースの売上：週の最初の営業日（月曜。祝日なら次の営業日）に送る1通にだけ添付する。
        # 作れなかったときは受注一覧だけ送る
        today = dt.datetime.now(JST).date()
        weekly = (a.ship or is_weekly_send_day(today)) and d == days[-1]
        extra = build_shipping(d, a.out) if weekly else []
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
