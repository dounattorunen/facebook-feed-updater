"""Pinterest 広告（カタログ）用の縦長フィード pinterest_catalog/pinterest_catalog.csv を作る。

facebook_feed.csv（Meta用・毎日更新）を読むだけで、ほかのファイルは変更しない。
Meta用との違い：
  - image_link は 1000x1500（2:3）の縦長画像。1枚目の商品画像から作り、文字は入れない
  - 画像は https://www.bath-ec.com/pinterest/catalog_img/{id}.jpg に置く（FTPへの転送はワークフローが行う）
  - 画像URLの「?v=」は、元画像の中身が変わったときだけ変わる（日替わりにしない）
  - additional_image_link は空にする（縦長でない画像・サイズ表などが広告に出るのを防ぐ）

縦長の作り方：
  - 元画像が縦長に近い（幅/高さが 0.6〜0.75）→ 2:3 に切り抜く
  - それ以外（正方形など）→ 幅いっぱいに置き、上下は画像の上端・下端の色で埋める
"""
import csv
import hashlib
import io
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "facebook_feed.csv")
OUTPUT = os.path.join(HERE, "pinterest_catalog.csv")
MANIFEST = os.path.join(HERE, "manifest.json")     # id → 元画像のハッシュ（変わったものだけ作り直す）
IMAGE_DIR = os.path.join(HERE, "images")           # 今回作った画像だけが入る（FTPへ転送する）
IMAGE_BASE_URL = "https://www.bath-ec.com/pinterest/catalog_img/"

W, H = 1000, 1500
CROP_MIN, CROP_MAX = 0.60, 0.75   # この幅/高さなら切り抜き、外れたらぼかし埋め
MIN_ROWS = 100                    # これより少なければ異常とみなし、前回のファイルを残す
FADE = 30                         # 画像と余白の境目をなじませる幅（px）
MIN_KEEP_RATIO = 0.6              # 前回の件数の6割を切っても同じ
FORCE = os.environ.get("FORCE_REBUILD") == "1"


def strip_v(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "v"]
    return urlunsplit(parts._replace(query=urlencode(query)))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def make_vertical(src):
    """元画像（PIL）から 1000x1500 の縦長画像を作る"""
    ratio = src.width / src.height
    if CROP_MIN <= ratio <= CROP_MAX:
        # 2:3 に切り抜く。上寄りに取る（着用画像は頭側に被写体の要が来やすい）
        if ratio > W / H:
            new_w = round(src.height * W / H)
            left = (src.width - new_w) // 2
            box = (left, 0, left + new_w, src.height)
        else:
            new_h = round(src.width * H / W)
            top = round((src.height - new_h) * 0.3)
            box = (0, top, src.width, top + new_h)
        return src.crop(box).resize((W, H), Image.LANCZOS)

    # 幅いっぱいに置き、上下は画像の上端・下端の平均色で埋める（境目は短くなじませる）
    fg = src.resize((W, round(src.height * W / src.width)), Image.LANCZOS)
    top_color = _edge_color(fg, top=True)
    bottom_color = _edge_color(fg, top=False)
    y0 = (H - fg.height) // 2
    canvas = Image.new("RGB", (W, H), top_color)
    canvas.paste(Image.new("RGB", (W, H - y0 - fg.height // 2), bottom_color), (0, y0 + fg.height // 2))
    mask = Image.new("L", fg.size, 255)
    ramp = ImageDraw.Draw(mask)
    for i in range(FADE):
        a = round(255 * (i + 1) / (FADE + 1))
        ramp.line([(0, i), (W, i)], fill=a)
        ramp.line([(0, fg.height - 1 - i), (W, fg.height - 1 - i)], fill=a)
    canvas.paste(fg, (0, y0), mask)
    return canvas


def _edge_color(im, top):
    """画像の上端（または下端）数行の平均色"""
    strip = im.crop((0, 0, im.width, 8)) if top else im.crop((0, im.height - 8, im.width, im.height))
    return tuple(strip.resize((1, 1), Image.BOX).getpixel((0, 0)))


def process(row, manifest):
    """1商品ぶんの画像処理。(id, ハッシュ, 作り直したか) を返す。失敗したら None"""
    item_id = row["id"].strip()
    src_url = strip_v(row["image_link"].strip())
    try:
        data = fetch(src_url)
        digest = hashlib.sha1(data).hexdigest()[:8]
        if not FORCE and manifest.get(item_id) == digest:
            return item_id, digest, False
        im = make_vertical(Image.open(io.BytesIO(data)).convert("RGB"))
        im.save(os.path.join(IMAGE_DIR, f"{item_id}.jpg"), "JPEG", quality=90)
        return item_id, digest, True
    except Exception as e:
        print(f"  画像スキップ {item_id}: {e}", file=sys.stderr)
        return None


def main():
    with open(SOURCE, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = [r for r in reader if r.get("id", "").strip() and r.get("image_link", "").strip()]
    if len(rows) < MIN_ROWS:
        sys.exit(f"元フィードが {len(rows)} 件しかありません。前回のファイルを残して終了します。")

    manifest = {}
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            manifest = json.load(f)
    os.makedirs(IMAGE_DIR, exist_ok=True)

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda r: process(r, manifest), rows))

    hashes, rebuilt = {}, 0
    for res in results:
        if res:
            hashes[res[0]] = res[1]
            rebuilt += res[2]

    out_rows = []
    for row in rows:
        item_id = row["id"].strip()
        digest = hashes.get(item_id) or manifest.get(item_id)
        if not digest:
            continue  # 画像を作れなかった商品はフィードに入れない
        out = dict(row)
        out["image_link"] = f"{IMAGE_BASE_URL}{item_id}.jpg?v={digest}"
        if "additional_image_link" in out:
            out["additional_image_link"] = ""
        out_rows.append(out)

    prev = 0
    if os.path.exists(OUTPUT):
        with open(OUTPUT, encoding="utf-8-sig", newline="") as f:
            prev = sum(1 for _ in csv.DictReader(f))
    if len(out_rows) < MIN_ROWS or (prev and len(out_rows) < prev * MIN_KEEP_RATIO):
        sys.exit(f"{len(out_rows)} 件しか作れませんでした（前回 {prev} 件）。前回のファイルを残して終了します。")

    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(out_rows)
    manifest.update(hashes)
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=0, sort_keys=True)
    print(f"{len(out_rows)}件を出力。画像を作り直したのは {rebuilt} 件。")


if __name__ == "__main__":
    main()
