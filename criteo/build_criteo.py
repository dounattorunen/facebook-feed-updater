"""Criteo 専用の商品フィード criteo/criteo_feed.csv を作る。

facebook_feed.csv（Meta用・毎日更新）を読むだけで、ほかのファイルは変更しない。
Meta用との違い：
  - additional_image_link を入れない（サイズ表や注意書きの画像が広告に出るのを防ぐ）
  - image_link は1枚目の画像。日替わりの「?v=」は外す
  - product_type / gender / age_group / mpn を足す
product_type は product_types.csv（Criteo に登録済みだった分類）を使い、無い商品は商品名から決める。
「sale」は sale_price がある商品に自動で付ける。
"""
import concurrent.futures
import csv
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "facebook_feed.csv")
TYPES = os.path.join(HERE, "product_types.csv")
OUTPUT = os.path.join(HERE, "criteo_feed.csv")

FIELDS = [
    "id", "title", "description", "link", "image_link", "price", "sale_price",
    "availability", "condition", "brand", "mpn", "google_product_category",
    "product_type", "gender", "age_group", "custom_label_0", "custom_label_1",
]
TYPE_TOP = "ファッション・アクセサリー"
BAG_WORDS = r"バッグ|リュック|サコッシュ|ポシェット"
TYPE_WORDS = ["傘", "ブーツ", "サンダル", "ミュール",
              "スニーカー", "ローファー", "モカシン", "スリッポン", "パンプス", "バレエ"]
MIN_ROWS = 100          # これより少なければ異常とみなし、前回のファイルを残す
MIN_KEEP_RATIO = 0.6    # 前回の件数の6割を切っても同じ
MAX_SKIP_RATIO = 0.1    # 必須項目が空で外す商品がこれを超えたら、フィード全体の異常とみなす
REQUIRED = ("id", "title", "link", "image_link", "price", "availability")


def image_missing(url):
    """画像が「無い」と分かったときだけ True。通信の失敗などは True にしない（一斉に外れないように）"""
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as res:
                return not res.headers.get("Content-Type", "").startswith("image/")
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return True
            if method == "GET":
                return False
        except Exception:
            return False
    return False


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def product_type(row, types):
    base = types.get(row["id"])
    if not base:
        words = ["バッグ"] if re.search(BAG_WORDS, row["title"]) else [w for w in TYPE_WORDS if w in row["title"]]
        base = f"{TYPE_TOP} > " + ("・".join(words) or "靴")
    return base + ("・sale" if row.get("sale_price") else "")


def gender(title):
    mens = re.search(r"メンズ|紳士|男性", title)
    womens = re.search(r"レディース|婦人|女性", title)
    return "unisex" if mens and womens else "male" if mens else "female"


def build(row, types):
    out = {k: (row.get(k) or "").strip() for k in FIELDS}
    out["image_link"] = out["image_link"].split("?")[0]
    out["mpn"] = out["mpn"] or out["id"]
    out["product_type"] = product_type(out, types)
    out["gender"] = gender(out["title"])
    out["age_group"] = "adult"
    return out


def check(rows):
    errors = []
    if len(rows) < MIN_ROWS:
        errors.append(f"商品数が少なすぎます（{len(rows)}件）")
    if os.path.exists(OUTPUT):
        before = len(read_csv(OUTPUT))
        if len(rows) < before * MIN_KEEP_RATIO:
            errors.append(f"商品数が急に減りました（{before}件 → {len(rows)}件）")
    if len({r["id"] for r in rows}) != len(rows):
        errors.append("id が重複しています")
    for r in rows:
        # 商品番号の先頭の0が消えると、サイトのCriteoタグの番号と合わなくなる
        if r["link"].split("?")[0].rstrip("/").split("/")[-1] != r["id"]:
            errors.append(f"{r['id']}: id と商品ページのURLが一致しません")
    return errors


def main():
    types = {r["id"]: r["product_type"] for r in read_csv(TYPES)}
    rows, skipped = [], []
    for src in read_csv(SOURCE):
        r = build(src, types)
        missing = [k for k in REQUIRED if not r[k]]
        # 画像の準備中の新商品などは、その商品だけ外して更新を続ける
        (skipped if missing else rows).append((r, missing) if missing else r)
    # 画像の欄はあっても、まだアップされていない商品も外す（画像が入れば次の更新で戻る）
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        gone = list(ex.map(lambda r: image_missing(r["image_link"]), rows))
    skipped += [(r, ["image_link（画像が開けない）"]) for r, g in zip(rows, gone) if g]
    rows = [r for r, g in zip(rows, gone) if not g]
    for r, missing in skipped:
        print(f"::warning title=Criteoフィード::{r['id']} は {', '.join(missing)} が空のため外しました")
    errors = check(rows)
    if len(skipped) > (len(rows) + len(skipped)) * MAX_SKIP_RATIO:
        errors.append(f"必須項目が空の商品が多すぎます（{len(skipped)}件）")
    if errors:
        print("::error title=Criteoフィード::前回のファイルを残しました。" + " / ".join(errors[:10]))
        sys.exit(1)
    tmp = OUTPUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, OUTPUT)
    stock = sum(r["availability"] == "in stock" for r in rows)
    print(f"Criteo用フィードを出力しました：{len(rows)}商品（在庫あり {stock} / 在庫切れ {len(rows) - stock}）")


if __name__ == "__main__":
    main()
