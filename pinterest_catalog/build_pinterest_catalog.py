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

商品ごとの指定（pinterest_catalog/overrides.csv、チェック用HTMLの「CSVで保存」の出力）：
  - image_index … 使う画像（1=image_link、2以降=additional_image_link の順）
  - mode … cover=切り出し（余白なし）/ fit=全体を収める（余白は bg 色）/ exclude=カタログに入れない
  - x_percent … cover のとき、左右どこを切り出すか（0=左端、100=右端）
  - valign … fit のとき、上寄せ top / 中央 center / 下寄せ bottom
  - bg … fit のときの背景色（#rrggbb）
  指定のない商品は、上の標準の作り方になる。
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
OVERRIDES_CSV = os.path.join(HERE, "overrides.csv")


def load_overrides():
    """商品ごとの指定を読む。ファイルがなければ指定なし"""
    if not os.path.exists(OVERRIDES_CSV):
        return {}
    out = {}
    with open(OVERRIDES_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            item_id = (r.get("id") or "").strip()
            if not item_id:
                continue
            mode = (r.get("mode") or "cover").strip()
            if mode not in ("cover", "fit", "exclude"):
                continue
            try:
                idx = max(1, int(r.get("image_index") or 1))
                x = min(100, max(0, float(r.get("x_percent") or 50)))
            except ValueError:
                continue
            valign = (r.get("valign") or "center").strip()
            if valign not in ("top", "center", "bottom"):
                valign = "center"
            bg = (r.get("bg") or "#ffffff").strip()
            if not (len(bg) == 7 and bg.startswith("#")):
                bg = "#ffffff"
            out[item_id] = {"idx": idx, "mode": mode, "x": x, "valign": valign, "bg": bg}
    return out


OVERRIDES = {}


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


def make_with_override(src, ov):
    """商品ごとの指定（cover / fit）で 1000x1500 の画像を作る"""
    if ov["mode"] == "fit":
        scale = min(W / src.width, H / src.height)
        fw, fh = max(1, round(src.width * scale)), max(1, round(src.height * scale))
        fg = src.resize((fw, fh), Image.LANCZOS)
        r, g, b = (int(ov["bg"][i:i + 2], 16) for i in (1, 3, 5))
        canvas = Image.new("RGB", (W, H), (r, g, b))
        y = {"top": 0, "center": (H - fh) // 2, "bottom": H - fh}[ov["valign"]]
        canvas.paste(fg, ((W - fw) // 2, y))
        return canvas
    # cover：枠いっぱいに拡大し、はみ出した分を切る（左右の位置は x%、上下は中央）
    scale = max(W / src.width, H / src.height)
    cw, ch = max(W, round(src.width * scale)), max(H, round(src.height * scale))
    big = src.resize((cw, ch), Image.LANCZOS)
    left = round((cw - W) * ov["x"] / 100)
    top = round((ch - H) * 0.5)
    return big.crop((left, top, left + W, top + H))


def _edge_color(im, top):
    """画像の上端（または下端）数行の平均色"""
    strip = im.crop((0, 0, im.width, 8)) if top else im.crop((0, im.height - 8, im.width, im.height))
    return tuple(strip.resize((1, 1), Image.BOX).getpixel((0, 0)))


def process(row, manifest):
    """1商品ぶんの画像処理。(id, ハッシュ, 作り直したか) を返す。失敗したら None"""
    item_id = row["id"].strip()
    ov = OVERRIDES.get(item_id)
    src_url = strip_v(row["image_link"].strip())
    if ov:
        extras = [strip_v(u.strip()) for u in (row.get("additional_image_link") or "").split(",") if u.strip()]
        candidates = [src_url] + extras
        if ov["idx"] <= len(candidates):
            src_url = candidates[ov["idx"] - 1]
        else:
            print(f"  指定の画像番号が範囲外 {item_id}: {ov['idx']}（1枚目を使う）", file=sys.stderr)
    try:
        data = fetch(src_url)
        # 元画像の中身と、指定の内容の両方が変わったときだけ作り直す
        sig = "" if not ov else f"|{ov['mode']}|{ov['x']}|{ov['valign']}|{ov['bg']}"
        digest = hashlib.sha1(data + sig.encode()).hexdigest()[:8]
        if not FORCE and manifest.get(item_id) == digest:
            return item_id, digest, False
        src_im = Image.open(io.BytesIO(data)).convert("RGB")
        im = make_with_override(src_im, ov) if ov else make_vertical(src_im)
        im.save(os.path.join(IMAGE_DIR, f"{item_id}.jpg"), "JPEG", quality=90)
        return item_id, digest, True
    except Exception as e:
        print(f"  画像スキップ {item_id}: {e}", file=sys.stderr)
        return None


def main():
    global OVERRIDES
    OVERRIDES = load_overrides()
    excluded = {i for i, o in OVERRIDES.items() if o["mode"] == "exclude"}
    OVERRIDES = {i: o for i, o in OVERRIDES.items() if o["mode"] != "exclude"}
    with open(SOURCE, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames)
        rows = [r for r in reader if r.get("id", "").strip() and r.get("image_link", "").strip()]
    if len(rows) < MIN_ROWS:
        sys.exit(f"元フィードが {len(rows)} 件しかありません。前回のファイルを残して終了します。")

    n_before = len(rows)
    rows = [r for r in rows if r["id"].strip() not in excluded]   # 「広告に使わない」商品はカタログに入れない
    print(f"指定あり {len(OVERRIDES)} 件、カタログから除外 {n_before - len(rows)} 件")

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
        out["custom_label_2"] = "vertical"   # 縦長カタログの商品の印。広告の商品グループはこの印で絞る
        out_rows.append(out)

    prev = 0
    if os.path.exists(OUTPUT):
        with open(OUTPUT, encoding="utf-8-sig", newline="") as f:
            prev = sum(1 for _ in csv.DictReader(f))
    # 前回との比較は、今回のカタログ対象（除外を引いた後）の件数を上限にする（除外を増やしても止まらないように）
    base = min(prev, len(rows)) if prev else len(rows)
    if len(out_rows) < MIN_ROWS or len(out_rows) < base * MIN_KEEP_RATIO:
        sys.exit(f"{len(out_rows)} 件しか作れませんでした（前回 {prev} 件）。前回のファイルを残して終了します。")

    if "custom_label_2" not in fieldnames:
        fieldnames.append("custom_label_2")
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
