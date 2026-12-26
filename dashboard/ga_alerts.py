"""サイト分析（ga.json）から、前日の異常を拾って「朝のお知らせ」の文面を作る

- 送り先は村上さんだけ。異常がない日は送らない（alert = false）
- このリポジトリは公開なので、数字や文面はログに出さず、--out のファイルにだけ書く
- メールを送る部分は売上ダッシュボード側（sales_dashboard.yml）が持つ

使い方: python dashboard/ga_alerts.py --ga /tmp/site/ga.json --out /tmp/ga_alert.json
出力: {"alert": true/false, "subject": "...", "body": "..."}
"""
import argparse
import datetime as dt
import json
import re
import sys

ATC_START = "2026-12-18"     # add_to_cart の計測開始日
DASH = "https://www.bath.co.jp/sales/ga.html"


def build(d):
    start = dt.date.fromisoformat(d["range"]["from"])
    i2d = lambda i: (start + dt.timedelta(days=i)).isoformat()   # noqa: E731
    daily = {r[0]: r for r in d["daily"]}
    last = max(daily)
    y = daily[last]
    prev = [daily[i] for i in range(last - 28, last) if i in daily]
    avg_s = sum(r[1] for r in prev) / max(len(prev), 1)
    avg_p = sum(r[3] for r in prev) / max(len(prev), 1)
    day = i2d(last)
    items = []

    # 1) 購入・セッションの急減
    if avg_p and y[3] < avg_p / 2:
        items.append(f"・前日の購入が {y[3]} 件で、28日平均（{avg_p:.1f}件）の半分を下回っています。カートや購入計測の不具合がないか確認してください。")
    if avg_s and y[1] < avg_s / 2:
        items.append(f"・前日のセッションが {y[1]:,} で、28日平均（{avg_s:,.0f}）の半分を下回っています。GAのタグが消えていないか確認してください。")

    # 2) カート投入の計測が止まっていないか
    if day >= ATC_START and y[5] == 0:
        items.append("・前日のカート投入（add_to_cart）が0件です。商品ページの計測タグ（任意測定タグ「GA4_add_to_cart」）が外れていないか確認してください。")

    # 3) LINE：UTMの付け忘れ（配信名の無いLINE流入が急に増えた）
    names = d["dict"]["src"]
    other_y, other_avg = 0, 0
    for r in d.get("src", []):
        p = names[r[1]].split(" / ")
        if p[0] != "line":
            continue
        if re.search(r"LINE\d{8}", " / ".join(p[1:])):
            continue
        if p[1] not in ("richmenu", "display", "step"):   # step は新しい友だちへの自動配信
            if r[0] == last:
                other_y += r[2]
            elif last - 28 <= r[0] < last:
                other_avg += r[2] / 28
    if other_y >= 30 and other_y >= other_avg * 3:
        items.append(f"・前日、配信名（LINE＋日付）の付いていないLINEからのセッションが {other_y:,} ありました（いつもは1日 {other_avg:.0f} 程度）。配信のURLにUTMを付け忘れていないか確認してください。")

    # 5) 広告からの流入の急減（前週・前々週の同じ曜日の平均と比べる）
    #    広告の流入元は前日分でも早く確定するので、前日で判定する（自然検索などは確定が遅いので見ない）
    def ad_group(name):
        p = (name.split(" / ") + ["", ""])[:2]
        src, med = p[0].lower(), p[1].lower()
        if src == "google" and med == "cpc":
            return "Google広告"
        if re.search(r"facebook|instagram|^ig$|meta", src) and med not in ("referral", "organic", "(none)", ""):
            return "Meta広告"
        if src == "criteo":
            return "Criteo"
        return None
    mins = {"Google広告": 100, "Meta広告": 40, "Criteo": 25}   # 普段これより少ない媒体は、減っても知らせない
    by = {}
    for r in d.get("src", []):
        if r[0] not in (last, last - 7, last - 14):
            continue
        g = ad_group(names[r[1]])
        if g:
            o = by.setdefault(g, {})
            o[r[0]] = o.get(r[0], 0) + r[2]
    for g, lim in mins.items():
        o = by.get(g, {})
        base = (o.get(last - 7, 0) + o.get(last - 14, 0)) / 2
        y_ = o.get(last, 0)
        if base >= lim and y_ < base / 2:
            items.append(f"・前日の{g}からのセッションが {y_:,} で、前週・前々週の同じ曜日の平均（{base:,.0f}）の半分を下回っています。広告の停止・予算切れ・商品の不承認などがないか、代理店に確認してください。")

    # 4) 末尾「/」の重複URL（新しく出て、前日に3回以上表示されたもの）
    sl = [r for r in (d.get("slash_yday") or []) if r[1] >= 3]   # 外からの偶然の1〜2回は知らせない
    if sl:
        ex = "、".join(f"{p}（{v}回）" for p, v in sl[:5])
        items.append(f"・前日、末尾に「/」が付いたURLが新しく表示されました：{ex}" + (f" ほか{len(sl) - 5}件" if len(sl) > 5 else "") + "。どこかに「/」付きのリンクが新しくできていないか確認してください。")

    if not items:
        return {"alert": False}
    body = (f"{day} のサイト分析で、確認してほしいことが {len(items)} 件あります。\n\n" + "\n\n".join(items) +
            f"\n\nサイト分析：{DASH}\n（このメールは異常があった日だけ送っています）")
    return {"alert": True, "subject": f"【サイト分析】{day} 確認してほしいことが{len(items)}件あります", "body": body}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ga", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        d = json.load(open(a.ga, encoding="utf-8"))
        if d.get("v") != 2:
            raise ValueError
        res = build(d)
    except Exception:
        # 判定できなかったときは何も書かずに 1 で終わる（売上側は記録せず、次の回でもう一度判定する）
        print("お知らせの判定ができませんでした")
        return 1
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print("お知らせの判定が済みました")   # 中身はログに出さない
    return 0


if __name__ == "__main__":
    sys.exit(main())
