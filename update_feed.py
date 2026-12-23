import os
import csv
import html
import re
import urllib.request
from urllib.error import HTTPError, URLError
import time
import ssl
import concurrent.futures
import threading
import glob
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

# ==========================================
# 1. 基本設定
# ==========================================
# futureshopのフィードURL
url = "https://ifeed.future-shop.net/sn/bath_d397e513c0bb34b415af1207cab70e4e58b03b2dbee4cdec30280e14be472338.csv"
output_file = "facebook_feed.csv"
chatgpt_output_file = "chatgpt_feed.csv" 
STORE_NAME = "BATH ONLINE SHOP"          

# Macローカルでのテスト用（SSL証明書エラー回避）
ssl._create_default_https_context = ssl._create_unverified_context

# ==========================================
# 2. テキスト処理・フォーマット設定
# ==========================================
COMMENT_TAG_PATTERN = re.compile(r"<[^<>]*>")
MULTI_SPACE_PATTERN = re.compile(r"[  ]{2,}")
ITEM_NO_PATTERN = re.compile(r"^(No\.|品番)\s*[A-Za-z0-9-]+\s*", re.IGNORECASE)
# ★追加：説明文の途中にあっても見つけ出せるパターン（先頭縛りの ^ を外したもの）
DESC_NO_PATTERN = re.compile(r"(No[\.,、]|品番)\s*[A-Za-z0-9\-]+\s*", re.IGNORECASE)
PROMO_SYMBOL_PATTERN = re.compile(r"[●◆■★].*$")
# ★追加：返品交換不可などのネガティブワードをまとめて削除する正規表現
NEGATIVE_WORD_PATTERN = re.compile(r"※?(返品・交換不可|交換返品不可|返品交換不可)※?")

# 抽出したい機能キーワード
FEATURE_KEYWORDS = ["幅広", "甲高", "歩きやすい", "日本製", "撥水", "防水", "軽量", "軽い", "洗える", "3E", "柔らかい", "痛くない", "ムレない"]
BRAND_NAMES = ["クロールバリエ", "COULEUR VARIE", "バスクラフト", "BATH CRAFT", "newmo", "elevage"]

def clean_text(text):
    if not text:
        return text
    text = text.replace("<!--", "").replace("-->", "")
    text = COMMENT_TAG_PATTERN.sub("", text)
    text = text.replace("<", "").replace(">", "")
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = MULTI_SPACE_PATTERN.sub(" ", text)
    text = text.strip()
    # ★変更：説明文の最初の方にある「カラーバリエーション」や色名を飛ばして、
    # 「No.」や「品番」から文章が始まるようにカットする
    match = DESC_NO_PATTERN.search(text)
    # 最初から500文字以内に「No.」が見つかった場合、それより前をすべて消す
    if match and match.start() < 500:
        text = text[match.start():]
        
    return text.strip()

def strip_html_to_text(html_text):
    """管理画面の商品説明文HTMLをプレーンテキストに変換"""
    if not html_text:
        return ""
    text = re.sub(r"<!--.*?-->", "", html_text, flags=re.DOTALL)  # コメントごと削除
    text = re.sub(r"<[^>]+>", " ", text)                          # タグを空白に
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

# ==========================================
# goods_*.csv（管理画面の商品データ一括ダウンロード）の読み込み
# ==========================================
# このスクリプトが goods CSV から使う列。管理画面「商品データ一括登録項目設定」で
# 以下がOFFにされると、説明文・タイトルが黙って劣化するため、欠けていたら停止する。
#   商品番号 / 商品名 / メイングループ … 固定項目（常に出力される）
#   商品説明文       … 「商品説明HTMLタグ」にチェック
#   キーワード       … 「キーワード」にチェック
GOODS_REQUIRED_COLUMNS = ["商品番号", "商品名", "メイングループ", "商品説明文", "キーワード"]
GOODS_MIN_ROWS = 100  # これより少なければダウンロード範囲の誤りとみなす

ITEM_KEYWORDS = {}     # 商品番号 → futureshopのキーワード（サイト内検索用）
ITEM_LIST_PRICES = {}  # 商品番号 → 定価（load_goods で埋める。ChatGPTフィードの price / sale_price 用）
ITEM_REGULAR_PRICES = {}  # 商品番号(小文字) → 定価（表示方法に関係なく。サイト内検索の補完用）

def load_goods():
    """goods_*.csv を1回だけ読み、説明文・特徴・商品名の辞書を返す"""
    desc_dict, feature_dict, title_dict, group_dict = {}, {}, {}, {}
    goods_files = glob.glob("goods_*.csv")
    if not goods_files:
        print("※ goods_*.csv が見つかりません。フィードの値のみで処理します。")
        return desc_dict, feature_dict, title_dict, group_dict

    latest_goods_file = sorted(goods_files)[-1]
    print(f"商品データ {latest_goods_file} を読み込みます...")

    with open(latest_goods_file, "r", encoding="cp932", errors="replace") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        missing = [c for c in GOODS_REQUIRED_COLUMNS if c not in header]
        if missing:
            raise SystemExit(
                f"\n[エラー] {latest_goods_file} に必要な列がありません: {missing}\n"
                "futureshop管理画面「商品データ一括登録項目設定」で該当項目にチェックを入れ、"
                "CSVをダウンロードし直してください。\n"
                f"必要な列: {GOODS_REQUIRED_COLUMNS}"
            )
        rows = list(reader)

    if len(rows) < GOODS_MIN_ROWS:
        raise SystemExit(
            f"\n[エラー] {latest_goods_file} の行数が {len(rows)} 件しかありません"
            f"（想定 {GOODS_MIN_ROWS} 件以上）。全商品を対象にダウンロードし直してください。"
        )

    for row in rows:
        item_id = str(row.get("商品番号", "")).strip()
        if not item_id:
            continue
        raw_html = row.get("商品説明文", "")
        if raw_html:
            desc_dict[item_id] = strip_html_to_text(raw_html)
        name = row.get("商品名", "").strip()
        if name:
            title_dict[item_id] = name
        group_dict[item_id] = row.get("メイングループ", "").strip()
        # ChatGPT用 sale_price：サイトに定価（取り消し線）を表示している商品だけ定価を控える
        list_price = str(row.get("定価", "")).strip()
        try:
            if list_price:
                ITEM_REGULAR_PRICES[item_id.lower()] = int(float(list_price))
        except ValueError:
            pass
        if list_price and str(row.get("定価表示方法", "")).strip() == "1":
            try:
                ITEM_LIST_PRICES[item_id] = int(float(list_price))
            except ValueError:
                pass
        keywords_str = row.get("キーワード", "")
        if keywords_str:
            ITEM_KEYWORDS[item_id] = keywords_str
            keywords = [k.strip() for k in keywords_str.split(",")]
            matched = [k for k in keywords if k in FEATURE_KEYWORDS]
            if matched:
                feature_dict[item_id] = list(dict.fromkeys(matched))

    print(f"{len(rows)}行を読み込みました（説明文 {len(desc_dict)}件 / 商品名 {len(title_dict)}件 / 特徴 {len(feature_dict)}件）")
    return desc_dict, feature_dict, title_dict, group_dict

# 起動時に一度だけ読み込み
ITEM_DESCRIPTIONS, ITEM_FEATURES, ITEM_TITLES, ITEM_GROUPS = load_goods()

# ==========================================
# 洗えないブランドのチェック
# ==========================================
# newmo / BATH CRAFT / BATH ROOM は洗えないため、「洗える」系の表現を載せない。
# ブランドは goods CSV のメイングループで判定（フィードのbrand列は全商品COULEUR VARIEのため使えない）。
# goods CSVに無い商品は商品名の文字列で判定する。
NON_WASHABLE_GROUP_PREFIXES = ("newmo", "BATH CRAFT", "BATH ROOM")
NON_WASHABLE_NAME_PATTERN = re.compile(r"newmo|ニューモ|BATH\s*CRAFT|バスクラフト|BATH\s*ROOM|バスルーム", re.IGNORECASE)
# 商品そのものが洗えると読める表現（「洗練」は対象外）
WASHABLE_CLAIM_PATTERN = re.compile(r"洗える|洗えて|丸洗い|洗濯機|洗濯可|洗濯OK|洗濯ＯＫ|水洗い|ウォッシャブル|washable", re.IGNORECASE)
# 問題ない文脈：否定表現、またはインソール・中敷だけ洗える場合
WASHABLE_OK_PATTERN = re.compile(r"(インソール|中敷)[^。]*$")  # 同じ文の中でインソール・中敷の話をしている
BODY_WASH_PATTERN = re.compile(r"丸洗い|洗濯機|ウォッシャブル|washable", re.IGNORECASE)  # 靴本体の話なのでインソール文脈でも警告
WASHABLE_NEGATION_PATTERN = re.compile(r"^[^。、]{0,12}(ません|ない|不可|NG)")
WASH_WARNINGS = []

def is_non_washable(item_id, title=""):
    group = ITEM_GROUPS.get(item_id, "")
    if group:
        return group.startswith(NON_WASHABLE_GROUP_PREFIXES)
    return bool(NON_WASHABLE_NAME_PATTERN.search(title or ""))

def find_washable_claims(text):
    """洗えると読める箇所の前後を返す（インソール限定・否定表現は除外）"""
    hits = []
    for m in WASHABLE_CLAIM_PATTERN.finditer(text or ""):
        before = text[max(0, m.start() - 80):m.start()]
        after = text[m.end():m.end() + 20]
        insole_only = WASHABLE_OK_PATTERN.search(before) and not BODY_WASH_PATTERN.search(m.group())
        if insole_only or WASHABLE_NEGATION_PATTERN.search(after):
            continue
        hits.append(text[max(0, m.start() - 15):m.end() + 15])
    return hits[:1]  # 同じ商品・同じ欄は1件に集約
# titleのクリーニングはHTML除去のみ。description用のNo.カット処理は使わない
def clean_title_text(text):
    if not text:
        return text
    text = text.replace("<!--", "").replace("-->", "")
    text = COMMENT_TAG_PATTERN.sub("", text)
    text = text.replace("<", "").replace(">", "")
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = MULTI_SPACE_PATTERN.sub(" ", text)
    text = text.strip()
    # 途中で切れた商品名（フィード側で文字数が切られ「【2026秋冬新作・新色」で終わる等）は、閉じ括弧を補う
    if text.count("【") > text.count("】"):
        text += "】"
    return text

# 位置を問わず「No./NO,/№/品番」＋番号（スラッシュ区切りの複数品番も含む）を除去
ITEM_NO_PATTERN = re.compile(
    r"(№|No[\.,、]?|品番)\s*[0-9A-Za-z\-]+(?:\s*[/／]\s*[0-9A-Za-z\-]+)*\s*",
    re.IGNORECASE
)
NEWMO_NAME_PATTERN = re.compile(r"newmo\s*[〈<（(]?\s*ニューモ\s*[〉>）)]?|ニューモ|newmo", re.IGNORECASE)
ELEVAGE_NAME_PATTERN = re.compile(r"elevage\s*[〈<（(]?\s*エルバージュ\s*[〉>）)]?|エルバージュ|elevage", re.IGNORECASE)
# 商品名に入っている長いキャッチコピーのうち、商品名としては不要な部分
TITLE_DROP_PHRASES = re.compile(r"を使用した初シューズブランド")
# 特徴語を【】に移したあと、商品名の本体がこの文字数以下になるなら特徴語を名前に残す（例: 軽量パンプス → パンプス を防ぐ）
TITLE_MIN_CORE_LEN = 5

def title_core(title):
    t = re.sub(r"【.*?】|[\(（][^\)）]*[\)）]|※.*$|●.*$", "", title)
    for b in BRAND_NAMES:
        t = t.replace(b, "")
    return re.sub(r"[\s/／]+", "", t)
BRAND_PAIR_PATTERN = re.compile(r"(COULEUR\s*VARIE|BATH\s*CRAFT)\s*[\(（]\s*(クロールバリエ|バスクラフト)\s*[\)）]", re.IGNORECASE)
EMPTY_BRACKET_PATTERN = re.compile(r"\(\s*\)|（\s*）|〈\s*〉|「\s*」|【\s*】|\[\s*\]")

# ==========================================
# 新作表記の自動切り替え ＆ 不要な定型文の削除
# ==========================================
# Y春夏新作 : 〜Y年8月はそのまま / Y年9月〜Y+1年3月は「Y新作」 / Y+1年4月〜は削除
# Y秋冬新作 : 〜Y+1年3月はそのまま / Y+1年4月〜は削除
# Y新作     : 〜Y+1年3月はそのまま / Y+1年4月〜は削除
# 日付は実行日（日本時間）で判定。毎年自動で適用される。
TODAY = datetime.now(ZoneInfo("Asia/Tokyo")).date()

SEASON_LABEL_PATTERN = re.compile(
    r"([0-9０-９]{4})\s*年?\s*(春夏|秋冬|SS|ＳＳ|S/S|AW|ＡＷ|A/W|FW)?\s*新作", re.IGNORECASE)
SPRING_SUMMER = ("春夏", "SS", "ＳＳ", "S/S")
_REMOVED = "\x00"
SEP = r"[・、,，/／]"

REMOVE_PHRASE_PATTERNS = [
    # 「/スペシャルセール」「●スペシャルセール●」など（価格欄で割引を出すので商品名には不要。
    #  これを先に消さないと、後段の「セール」除去で「スペシャル」だけが残る）
    #  「スペシャル/スペシャルセール」のような打ち間違いの重複もまとめて消す
    re.compile(r"(?:[/／]?\s*スペシャル\s*(?=[/／]))*[/／]?\s*[●■★◆]?\s*スペシャル\s*セール\s*[●■★◆]?"),
    # ※予約商品と通常発送商品を一緒にご注文の場合は、予約商品が入荷後に同時発送となります
    re.compile(r"※?\s*予約商品と通常発送商品を一緒にご注文の場合は、?\s*予約商品が?\s*入荷後に?\s*同時発送となります。?"),
]

def _season_replace(m, today):
    year = int(unicodedata.normalize("NFKC", m.group(1)))
    season = (m.group(2) or "").upper()
    expire = (year + 1, 4)                     # Y+1年4月から削除
    now = (today.year, today.month)
    if now >= expire:
        return _REMOVED
    if season in SPRING_SUMMER and now >= (year, 9):
        return f"{year}新作"                   # Y年9月から「Y新作」
    return m.group(0)

def apply_label_rules(text, today=None):
    """新作表記の切り替えと、不要な定型文の削除（タイトル・説明文共通）"""
    if not text:
        return text
    for pat in REMOVE_PHRASE_PATTERNS:
        text = pat.sub("", text)
    today = today or TODAY
    text = SEASON_LABEL_PATTERN.sub(lambda m: _season_replace(m, today), text)
    if _REMOVED in text:
        # 削除した表記の後ろの「の」や区切り記号もいっしょに消す（例: 2024SS新作のサンダル → サンダル）
        text = re.sub(_REMOVED + r"の?\s*" + SEP + r"?\s*", "", text)
        text = text.replace(_REMOVED, "")
        # 【新色・】【・新色】のように残った区切り記号を掃除
        text = re.sub(SEP + r"\s*(?=[】\]）\)])", "", text)
        text = re.sub(r"(?<=[【\[（\(])\s*" + SEP, "", text)
        text = EMPTY_BRACKET_PATTERN.sub(" ", text)
        text = MULTI_SPACE_PATTERN.sub(" ", text).strip()
    return text

def format_title(original_title, item_id=""):
    title = original_title
    
    # ★追加：一番最初に「※返品・交換不可※」などのネガティブワードをすべて削除
    title = NEGATIVE_WORD_PATTERN.sub("", title)

    # 新作表記の切り替え・不要な定型文の削除
    title = apply_label_rules(title)
    
    # 不要な記号を削除
    title = ITEM_NO_PATTERN.sub("", title)
    title = PROMO_SYMBOL_PATTERN.sub("", title)
    
    # 既存の【】を抽出
    brackets = re.findall(r"【(.*?)】", title)
    title = re.sub(r"【.*?】", "", title)
    found_features = list(brackets)
    
    # goods.csvの特徴を追加
    if item_id in ITEM_FEATURES:
        found_features.extend(ITEM_FEATURES[item_id])
    
    # タイトル内の特徴を抽出して削除
    title_before_features = title
    removed_kws = []
    for kw in FEATURE_KEYWORDS:
        if kw in title:
            if kw not in found_features:
                found_features.append(kw)
                removed_kws.append(kw)
            title = title.replace(kw, "")
    # 抜いた結果「パンプス」「ブーツ」だけのような名前になるなら、特徴語は名前に残す（【】側からは外して重複させない）
    if title_core(title) and len(title_core(title)) <= TITLE_MIN_CORE_LEN:
        title = title_before_features
        found_features = [f for f in found_features if f not in removed_kws or f not in title]
            
    # 「英字(カタカナ)」併記のブランド名はカタカナだけにする（末尾にカタカナのブランド名が付くため、英字は不要）
    title = BRAND_PAIR_PATTERN.sub(r" \2 ", title)

    # newmo は「newmo ニューモ」「newmoニューモ」「newmo〈ニューモ〉」「ニューモ」と表記がばらつくので
    # すべて「newmo」に統一（下のブランド抽出で末尾に回る）。「×ことりっぷ」のように残るコラボ表記は「ことりっぷコラボ」に
    if ELEVAGE_NAME_PATTERN.search(title):
        title = ELEVAGE_NAME_PATTERN.sub(" elevage ", title)
    title = TITLE_DROP_PHRASES.sub(" ", title)
    if NEWMO_NAME_PATTERN.search(title):
        title = NEWMO_NAME_PATTERN.sub(" newmo ", title)
        title = re.sub(r"newmo\s*×\s*(\S+)", r"newmo \1コラボ", title)

    # ブランド名を抽出して削除
    found_brand = ""
    for brand in BRAND_NAMES:
        if brand in title:
            found_brand = brand
            title = title.replace(brand, "")
            break

    # ブランド名を抜いた後に残る空のカッコを削除（例: COULEUR VARIE(クロールバリエ) → COULEUR VARIE()）
    title = EMPTY_BRACKET_PATTERN.sub(" ", title)

    title = MULTI_SPACE_PATTERN.sub(" ", title).strip()
    
    # 並び替え結合
    final_title = ""
    # 洗えないブランドは「洗える」系の特徴を付けない
    if is_non_washable(item_id, original_title):
        found_features = [f for f in found_features if not WASHABLE_CLAIM_PATTERN.search(f)]

    # 靴以外（バッグ・傘など）には足の形のタグ（幅広・甲高・3E など）を付けない
    # （キーワード欄に靴用の語が入っている商品があるため。ChatGPT用・サイト内検索と同じ基準）
    category = cg_category(title)
    if category and not category.startswith("靴"):
        found_features = [f for f in found_features if f not in CG_SHOE_ONLY_FEATURES and f not in FOOT_ONLY_FEATURES]

    if found_features:
        unique_features = list(dict.fromkeys(found_features))
        features_str = "・".join(unique_features)
        final_title += f"【{features_str}】 "
        
    final_title += title
    
    if found_brand:
        final_title += f" {found_brand}"
        
    return final_title.strip()

# ==========================================
# 3. 画像確認・行処理
# ==========================================
# ==========================================
# 商品ページ（bath-ec.com）の取得：追加画像の番号と、色・サイズ別の在庫の両方に使う
# ==========================================
PRODUCT_PAGE_CACHE = {}
PRODUCT_PAGE_SEMAPHORE = threading.Semaphore(5)   # 自社サイトへの同時アクセスは5まで
MAX_ADDITIONAL_IMAGES = 10

def fetch_product_page(page_url):
    """商品ページのHTMLを返す（1回の実行で同じURLは1度だけ取得）。失敗したら None"""
    page_url = str(page_url or "").split("?")[0]
    if not page_url:
        return None
    if page_url in PRODUCT_PAGE_CACHE:
        return PRODUCT_PAGE_CACHE[page_url]
    body = None
    with PRODUCT_PAGE_SEMAPHORE:
        for attempt in range(2):
            try:
                req = urllib.request.Request(page_url, headers={"User-Agent": "Mozilla/5.0 (bath-feed-updater)"})
                with urllib.request.urlopen(req, timeout=20) as res:
                    body = res.read().decode("cp932", errors="replace")
                break
            except Exception:
                time.sleep(2)
    PRODUCT_PAGE_CACHE[page_url] = body
    return body

def page_image_urls(page_html, item_id):
    """商品ページに載っている画像（…/{id}-m-NN-ds.jpg 等）から、01以外の大きい画像(-pl.jpg)のURLを掲載順に返す。
    画像番号は連番とは限らない（例: 01, 04, 05, 08 …）"""
    if not page_html or not item_id:
        return []
    pat = re.compile(r"(https?://bath\.fs-storage\.jp/fs2cabinet/[^\"'\s]*?/" + re.escape(item_id) +
                     r"-m-)(\d{2})-(?:ds|pl|dl|l|s)\.jpg", re.IGNORECASE)
    urls, seen = [], set()
    for m in pat.finditer(page_html):
        num = m.group(2)
        if num == "01" or num in seen:
            continue
        seen.add(num)
        urls.append(f"{m.group(1)}{num}-pl.jpg")
    return urls


# メイン画像（1枚目）が未登録の商品は、Facebook用・ChatGPT用から外して警告を出す。
#   セールのために品番を枝分けした（特定の色だけセール等）直後は、画像が未登録のことがある。
#   親品番の画像で代用すると、違う色の写真になり得る（＝嘘になる）ので代用はしない。
#   Facebook用から外れるので、それを元にする Criteo用・Pinterest にも載らない。画像を登録すれば翌朝から載る。
NO_IMAGE_ITEMS = {}                 # 商品番号: 理由
NO_IMAGE_MAX_RATIO = 0.3            # これを超える数が「画像なし」なら確認の失敗とみなし、外さない
NO_IMAGE_NOTIFIED_FILE = "no_image_notified.json"   # メールで知らせ済みの品番（コミットして次回に引き継ぐ）
NO_IMAGE_ALERT_FILE = "no_image_alert.json"         # 今回のメールの中身（dashboard/send_alert.py が読む。コミットしない）

def write_no_image_alert(no_image, rows_by_id):
    """新しく画像未登録になった商品があるときだけ、メールの中身を書く。
    1日2回の実行で同じ商品を何度も知らせないよう、知らせ済みの品番を no_image_notified.json に残す
    （画像が登録されて一覧から消えた品番は記録からも消えるので、また未登録になれば再び知らせる）。"""
    import json
    try:
        notified = set(json.load(open(NO_IMAGE_NOTIFIED_FILE, encoding="utf-8")))
    except Exception:
        notified = set()
    current = set(no_image)
    new = sorted(current - notified)
    alert = {"alert": bool(new)}
    if new:
        lines = [
            "バスオンラインショップの商品フィード（Facebook・ChatGPT・Criteo・Pinterest）で、",
            "メイン画像が未登録の商品が見つかったため、フィードから外しました。",
            "futureshopで画像を登録すると、次の実行（毎日6時・12時）から自動でフィードに戻ります。",
            "",
            "■ 新しく見つかった商品",
        ]
        for item_id in new:
            r = rows_by_id.get(item_id, {})
            lines += [f"・{item_id}  {r.get('title', '')}".rstrip(),
                      f"　理由：{no_image[item_id]}",
                      f"　{str(r.get('link', '')).split('?')[0]}"]
        others = sorted(current - set(new))
        if others:
            lines += ["", "■ 以前からまだ画像が未登録の商品", "・" + "、".join(others)]
        lines += ["", "※ セールのために品番を枝分けした直後などに起こります。親品番の画像では代用していません。",
                  "（このメールは GitHub Actions の Update Facebook Feed から自動で送っています）"]
        alert["subject"] = f"【要対応】画像未登録の商品をフィードから外しました（{len(new)}件）"
        alert["body"] = "\n".join(lines)
    json.dump(alert, open(NO_IMAGE_ALERT_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(sorted(current), open(NO_IMAGE_NOTIFIED_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return new

def main_image_missing(image_url):
    """メイン画像が無ければ理由を、あれば空文字を返す（一時的な失敗に備えて1回やり直す）"""
    if not str(image_url or "").strip():
        return "画像URLが空（futureshopに画像未登録）"
    for attempt in range(2):
        if check_image_exists(image_url):
            return ""
        time.sleep(1)
    return "画像が開けない（未登録の可能性）"


def check_image_exists(image_url):
    try:
        req = urllib.request.Request(image_url, method='HEAD')
        with urllib.request.urlopen(req, timeout=3) as response:
            return response.status == 200
    except Exception:
        return False

def truncate_field(text, max_len):
    if text and len(text) > max_len:
        return text[:max_len].rstrip()
    return text

def process_row(row, timestamp):
    item_id = row.get("id", "")

    # 【0-1】説明文：goods CSV（管理画面の生データ）を優先し、無ければ従来通りフィードの値を使う
    if item_id in ITEM_DESCRIPTIONS:
        raw_desc = ITEM_DESCRIPTIONS[item_id]
    else:
        raw_desc = row.get("description", "")

    cleaned = clean_text(raw_desc)
    cleaned = re.sub(r"^カラーバリエーション\s*", "", cleaned)
    cleaned = apply_label_rules(cleaned)
    row["description"] = cleaned

    # 【0-2】タイトル：goods CSVの商品名を優先。専用の軽いクリーニングを使う（clean_textは使わない）
    if item_id in ITEM_TITLES:
        raw_title = ITEM_TITLES[item_id]
    else:
        raw_title = row.get("title", "")

    cleaned_title = clean_title_text(raw_title)
    row["title"] = format_title(cleaned_title, item_id)

    # 【A】メイン画像の処理
    original_url = row.get("image_link", "")
    if item_id:
        missing = main_image_missing(original_url)
        if missing:
            NO_IMAGE_ITEMS[item_id] = missing
    if original_url:
        separator = "&" if "?" in original_url else "?"
        row["image_link"] = f"{original_url}{separator}v={timestamp}"

    # 【B】追加画像：商品ページに載っている画像番号から作る（番号は飛び飛びのことがある）
    additional_urls = []
    if item_id:
        page_html = fetch_product_page(row.get("link", ""))
        if page_html is not None:
            for test_url in page_image_urls(page_html, item_id):
                if len(additional_urls) >= MAX_ADDITIONAL_IMAGES:
                    break
                if check_image_exists(test_url):
                    additional_urls.append(f"{test_url}?v={timestamp}")
        else:
            # 商品ページが取れなかったときは従来どおり 02 から順に探す
            dir_prefix = item_id[:3]
            for i in range(2, 7):
                test_url = f"https://bath.fs-storage.jp/fs2cabinet/{dir_prefix}/{item_id}/{item_id}-m-{i:02d}-pl.jpg"
                if check_image_exists(test_url):
                    additional_urls.append(f"{test_url}?v={timestamp}")
                else:
                    break
    row["additional_image_link"] = ",".join(additional_urls)

    # 【C】文字数の安全装置（Facebook/ChatGPT両フィードとも上限5000/150文字）
    row["description"] = truncate_field(row["description"], 5000)
    row["title"] = truncate_field(row["title"], 150)

    # 【D】洗えないブランドの最終チェック（説明文は自動で書き換えず、警告のみ）
    if is_non_washable(item_id, raw_title):
        for field in ("title", "description"):
            for snippet in find_washable_claims(row[field]):
                WASH_WARNINGS.append((item_id, ITEM_GROUPS.get(item_id, "?"), field, snippet))

    return row
# ==========================================
# 3.5 ChatGPT広告フィード専用の整形
# ==========================================
# ChatGPTはタイトルを文章として読むため、Meta用の【特徴羅列】タイトルとは別に
# 「ブランド 商品名 特徴(最大3つ)」の自然な形に作り直す。Meta用フィードには影響しない。
# 列名は OpenAI Product Feed Spec に合わせる（https://developers.openai.com/commerce/product-feeds/spec）

# メイングループ → (brand列の値, タイトル先頭に付ける表記)
CG_BRANDS = [
    ("COULEURVARIE relaxing", "COULEUR VARIE", "クロールバリエ リラクシング"),
    ("COULEUR VARIE", "COULEUR VARIE", "クロールバリエ"),
    ("newmo", "newmo", "newmo"),
    ("BATH CRAFT", "BATH CRAFT", "バスクラフト"),
    ("BATH ROOM", "BATH ROOM", "バスルーム"),
    ("elevage", "elevage", "elevage"),
]
# goods CSVに無い商品はタイトルの文字列でブランドを判定
CG_BRAND_NAME_PATTERNS = [
    (re.compile(r"newmo|ニューモ", re.I), 1),
    (re.compile(r"BATH\s*CRAFT|バスクラフト", re.I), 2),
    (re.compile(r"BATH\s*ROOM|バスルーム", re.I), 3),
    (re.compile(r"elevage|エルバージュ", re.I), 4),
]
# タイトルから消すブランド表記（長いものから）
CG_BRAND_WORDS = re.compile(
    r"COULEUR\s*VARIE\s*[\(（]\s*クロールバリエ\s*[\)）]|COULEUR\s*VARIE\s*relaxing|COULEUR\s*VARIE|"
    r"クロールバリエ\s*リラクシング|クロールバリエ|クロール\s*バリエ|BATH\s*CRAFT|バスクラフト|BATH\s*ROOM|バスルーム|"
    r"newmo|ニューモ|elevage|エルバージュ", re.I)
CG_NOTE_PATTERN = re.compile(
    r"※?\s*(返品・?交換不可|交換・?返品不可|返品対応可|返品可|予約商品と通常発送商品を一緒にご注文の場合は[^※【]*?同時発送となります。?)\s*※?"
    r"|※[^※【\(（]{0,30}$")  # ※返品・交換不可※ / ※返品対応可 / ※予約商品と… / 末尾の※注記
CG_SALE_PATTERN = re.compile(r"[●/／]?\s*セール\s*●?|在庫販売")
CG_VARIANT_CODE = re.compile(r"\bM\d+\.")                                # BATH CRAFT の「M2.」などの色コード
CG_MENS_PATTERN = re.compile(r"[/／]?\s*(メンズ|紳士|男性)\s*[/／]?")
CG_PAREN_PATTERN = re.compile(r"[\(（]([^\(\)（）]*)[\)）]")
CG_PROMO_TOKENS = re.compile(r"新作|新色|定番人気|人気商品|セール|在庫販売|再入荷|予約|限定|シリーズ")
CG_BRACKET_PATTERN = re.compile(r"【([^】]*)】")

# 特徴の表記ゆれをそろえ、優先度の高い順に最大3つ載せる
CG_FEATURE_ALIASES = {"軽い": "軽量", "撥水": "はっ水", "幅調整": "幅調整可能"}
CG_FEATURE_ORDER = ["幅広3E", "幅広2E", "幅広", "3E", "2E", "甲高", "幅調整可能", "日本製", "防水", "はっ水", "軽量",
                    "歩きやすい", "痛くない", "柔らかい", "ムレない", "洗える"]
CG_FEATURE_SCAN = FEATURE_KEYWORDS + ["2E", "幅調整", "はっ水"]
CG_MAX_FEATURES = 3

# 商品名 → product_category（上から順に最初に当たったもの）
CG_CATEGORIES = [
    (r"トートバッグ|トート", "バッグ > トートバッグ"),   # 「リボンバレエ刺繍 帆布トートバッグ」が靴扱いにならないよう先に判定
    (r"ルームシューズ", "靴 > ルームシューズ"),
    (r"ブーツ|ブーティ", "靴 > ブーツ"),
    (r"サンダル|ミュール|サボ", "靴 > サンダル"),
    (r"スニーカー", "靴 > スニーカー"),
    (r"ローファー|モカシン|ドライビング", "靴 > ローファー・モカシン"),
    (r"バレエ|オペラ", "靴 > バレエシューズ"),
    (r"パンプス", "靴 > パンプス"),
    (r"スリッポン|シューズ|シューティ", "靴 > フラットシューズ"),
    (r"傘|umbrella|parasol", "ファッション小物 > 傘"),
    (r"リュック", "バッグ > リュック"),
    (r"サコッシュ|ポシェット|ショルダー", "バッグ > ショルダーバッグ"),
    (r"バッグ|バック(?!ル|ベルト)", "バッグ"),
]
# 靴以外（バッグ・傘）には付けない特徴
CG_SHOE_ONLY_FEATURES = {"幅広3E", "幅広2E", "幅広", "3E", "2E", "甲高", "幅調整可能", "歩きやすい", "痛くない", "ムレない"}
CG_CATEGORIES = [(re.compile(p, re.I), c) for p, c in CG_CATEGORIES]


def cg_brand(item_id, raw_title):
    group = ITEM_GROUPS.get(item_id, "")
    for prefix, brand, label in CG_BRANDS:
        if group.startswith(prefix):
            return brand, label
    for pat, idx in CG_BRAND_NAME_PATTERNS:
        if pat.search(raw_title or ""):
            return CG_BRANDS[idx][1], CG_BRANDS[idx][2]
    return CG_BRANDS[1][1], CG_BRANDS[1][2]


def cg_features(text):
    found = [kw for kw in CG_FEATURE_SCAN if kw in text]
    return found


def cg_normalize_features(features, non_washable, is_shoe=True):
    feats = []
    for f in features:
        f = CG_FEATURE_ALIASES.get(f.strip(), f.strip())
        if not f or f in feats:
            continue
        if non_washable and WASHABLE_CLAIM_PATTERN.search(f):
            continue
        feats.append(f)
    if "3E" in feats:
        feats = [x for x in feats if x not in ("幅広", "3E", "2E")] + ["幅広3E"]
    elif "幅広" in feats and "2E" in feats:
        feats = [x for x in feats if x not in ("幅広", "2E")] + ["幅広2E"]
    if not is_shoe:
        feats = [x for x in feats if x not in CG_SHOE_ONLY_FEATURES]
    known = [f for f in CG_FEATURE_ORDER if f in feats]
    return known[:CG_MAX_FEATURES]


def cg_title(item_id, raw_title):
    """ChatGPT用タイトル：ブランド 商品名 特徴・特徴・特徴"""
    brand, brand_label = cg_brand(item_id, raw_title)
    non_washable = is_non_washable(item_id, raw_title)
    t = unicodedata.normalize("NFKC", html.unescape(clean_title_text(raw_title)))

    t = CG_NOTE_PATTERN.sub(" ", t)
    t = NEGATIVE_WORD_PATTERN.sub(" ", t)
    t = apply_label_rules(t)

    features = list(ITEM_FEATURES.get(item_id, []))
    # 【】の中身：販促語は捨て、特徴はfeaturesへ、それ以外（フリルタイプ等）は商品名に残す
    keep_words = []
    for inner in CG_BRACKET_PATTERN.findall(t):
        for tok in re.split(r"[・,、/]", inner):
            tok = tok.strip()
            if not tok or CG_PROMO_TOKENS.search(tok):
                continue
            if tok in CG_FEATURE_SCAN or tok in CG_FEATURE_ALIASES:
                features.append(tok)
            else:
                keep_words.append(tok)
    t = CG_BRACKET_PATTERN.sub(" ", t)

    # （）の中身：検索キーワードの羅列や販促は捨てる（特徴だけ拾う）。短い補足（チュール等）は残す
    def _paren(m):
        inner = m.group(1).strip()
        features.extend(cg_features(inner))
        tokens = [x for x in re.split(r"[\s,、・/]+", inner) if x]
        if len(tokens) >= 3 or CG_PROMO_TOKENS.search(inner) or "店舗" in inner or not inner:
            return " "
        return f"({inner})"
    t = CG_PAREN_PATTERN.sub(_paren, t)
    # 閉じカッコの無いキーワード羅列（商品名が途中で切れている）も同様に捨てる
    m_open = re.search(r"[\(（]([^\)）]*)$", t)
    if m_open:
        features.extend(cg_features(m_open.group(1)))
        t = t[:m_open.start()]

    mens = bool(CG_MENS_PATTERN.search(t))
    t = CG_MENS_PATTERN.sub(" ", t)
    t = CG_SALE_PATTERN.sub(" ", t)
    t = CG_VARIANT_CODE.sub(" ", t)
    t = BRAND_PAIR_PATTERN.sub(" ", t)

    # 品番より前にキャッチコピーがある場合（「…が登場No.374282 …」）は品番より後ろを商品名とする
    m = ITEM_NO_PATTERN.search(t)
    if m and m.start() > 0 and len(t[m.end():].strip()) >= 6:
        t = t[m.end():]
    t = ITEM_NO_PATTERN.sub(" ", t)
    t = PROMO_SYMBOL_PATTERN.sub(" ", t)
    t = CG_BRAND_WORDS.sub(" ", t)
    t = re.sub(r"×\s*ことりっぷ", " ことりっぷコラボ ", t)
    t = re.sub(r"^[\s/／・,、]+|[\s/／・,、]+$", "", t)
    t = EMPTY_BRACKET_PATTERN.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()

    # 商品名に既に含まれる特徴は重ねない
    features.extend(cg_features(raw_title))
    is_shoe = cg_category(t).startswith("靴")
    feats = [f for f in cg_normalize_features(features, non_washable, is_shoe) if f not in t]

    # 認知度より商品の中身で選ばれるため「商品名 特徴 ブランド」の順（ブランドはbrand列でも伝わる）
    parts = []
    if mens:
        parts.append("メンズ")
    parts.append(t)
    parts.extend(keep_words)
    title = " ".join(p for p in parts if p)
    if feats:
        title += " " + "・".join(feats)
    title += f" {brand_label}"
    return truncate_field(re.sub(r"\s+", " ", title).strip(), 150), brand, mens


def cg_description(desc):
    """先頭の「No.品番」を外し、商品の説明から始まるようにする"""
    d = unicodedata.normalize("NFKC", desc or "")
    d = re.sub(r"^\s*" + ITEM_NO_PATTERN.pattern, "", d, flags=re.I)
    d = CG_NOTE_PATTERN.sub(" ", d) if d.startswith("※") else d
    return truncate_field(re.sub(r"\s+", " ", d).strip(), 5000)


def cg_category(title):
    for pat, cat in CG_CATEGORIES:
        if pat.search(title):
            return cat
    return ""


# ==========================================
# 3.55 Google/Pinterestカタログ用の google_product_category
# ==========================================
# Google商品taxonomy（https://support.google.com/merchants/answer/6324436）のID。
# このフィード（facebook_feed.csv）はPinterestカタログのデータソースにも登録しているため、
# Pinterest側の診断で「google_product_categoryが未入力」の警告が出ていた分の対応。
# 既に上で作っている cg_category()（靴/バッグ/傘の判定）をそのまま流用する。
GOOGLE_CATEGORY_SHOES = "187"       # Apparel & Accessories > Shoes
GOOGLE_CATEGORY_BAGS = "6551"       # Apparel & Accessories > Handbags, Wallets & Cases
GOOGLE_CATEGORY_ACCESSORY = "167"   # Apparel & Accessories > Clothing Accessories（傘など）

def google_product_category_id(category):
    if category.startswith("バッグ"):
        return GOOGLE_CATEGORY_BAGS
    if category.startswith("ファッション小物"):
        return GOOGLE_CATEGORY_ACCESSORY
    # 判定が付かない場合も含め、店の主力である靴をデフォルトにする
    return GOOGLE_CATEGORY_SHOES


CHATGPT_FIELDNAMES = [
    "item_id", "title", "description", "url", "brand", "seller_name", "image_url", "additional_image_urls",
    "availability", "price", "sale_price", "condition", "product_category", "gender", "age_group", "gtin", "mpn",
]


# ==========================================
# ChatGPT用フィードから外す商品
# ==========================================
# ① 在庫切れ（futureshopフィードの availability が out of stock）… 毎日自動で判定。在庫が戻れば自動で復活
CHATGPT_EXCLUDE_OUT_OF_STOCK = True
# ② 傘（商品名に 傘 / umbrella / parasol）… CTRが低くCPCが高い、価格が低く採算が合わない（2026/10 広告実績より）
CHATGPT_EXCLUDE_TITLE_PATTERN = re.compile(r"傘|umbrella|parasol", re.IGNORECASE)
# ③' カテゴリごと外す（product_category の先頭一致）… バッグは訪問の約2割を占めるが注文がほぼ無い（2026/10 GA4より）
CHATGPT_EXCLUDE_CATEGORY_PREFIXES = ("バッグ",)
#    カテゴリ除外の例外として残す商品（在庫切れ・在庫極少の自動除外は通常どおりかかる）
CHATGPT_KEEP_IDS = {
    "4726y": "お財布ポシェット：ChatGPT広告で購入実績あり",
}
# ③ 個別に外す商品（商品番号: 理由）… 自動判定では拾えない事情で外したい商品があれば追加
#    例: "8515": "理由",   消せば翌朝から再掲載される
CHATGPT_EXCLUDE_IDS = {
}
# ④ 買える色・サイズがほとんど無い商品 … 毎朝、自社の商品ページ（bath-ec.com）の
#    バリエーション表を読み、「カートに入れる」が出ている組み合わせを数えて自動判定する。
#    以下のどちらかに当てはまれば除外（組み合わせが VARIANT_MIN_ROWS 未満の商品は対象外）
#      ・買える組み合わせが VARIANT_MAX_BUYABLE 以下（例: 35通り中1通り）
#      ・買える割合が VARIANT_MIN_RATIO 未満
#    商品ページが取れなかった商品は除外しない（判定不能＝掲載を続ける）。
CHATGPT_EXCLUDE_LOW_VARIANT_STOCK = True
VARIANT_MIN_ROWS = 3
VARIANT_MAX_BUYABLE = 1
VARIANT_MIN_RATIO = 0.15
VARIANT_FETCH_WORKERS = 5          # 自社サイトに負荷をかけないよう控えめに
VARIANT_TABLE_PATTERN = re.compile(
    r'<table[^>]*class="FS2_additional_image_tableVariation_table"[^>]*>(.*?)</table>', re.S)

# Facebook(Meta)用フィードの custom_label_0 に在庫の状態を入れる（フィードからは外さない）
#   在庫少   … 買える色・サイズが META_LOW_STOCK_MAX_BUYABLE 通り以下、または割合が META_LOW_STOCK_RATIO 未満
#              （2026/10 GA4：この層はFB DPAのキーイベント率が約1/3）
#   在庫切れ … フィードの availability が out of stock、または買える組み合わせが0
#   在庫あり … 上記以外 / 不明 … 商品ページを読み取れなかった
#   代理店は広告マネージャの商品セットで custom_label_0 を条件に配信除外・入札調整ができる
META_STOCK_LABEL_FIELD = "custom_label_0"
META_LOW_STOCK_MAX_BUYABLE = 1
META_LOW_STOCK_RATIO = 0.30
# 買える色・サイズが極端に少ない商品（ChatGPT用の除外と同じ基準：1通り以下 または 15%未満）は
# Facebook用フィードで availability を out of stock にして、カタログ広告の配信から自動で外す。
# 再入荷して商品ページで買える組み合わせが戻れば、翌朝の実行で in stock に戻る。
# （2026/9-10 FB DPA：該当48商品のキーイベント率0.69%、それ以外1.64%）
META_MARK_LOW_VARIANT_OUT_OF_STOCK = True

# Facebook(Meta)用フィードの custom_label_1 に「注力」を付ける商品（品番の先頭一致：174601 → 174601, 174601-2）
#   GA4 eコマース（2026/8/1〜10/26）で閲覧→購入率が平均(0.78%)を上回り、在庫に余裕がある秋冬向け商品
#   代理店は custom_label_1 = 注力 の商品セットに予算を厚くする。入れ替えはこのリストを編集するだけ
META_FOCUS_LABEL_FIELD = "custom_label_1"
META_FOCUS_IDS = [
    "174601",   # newmo 厚底ローファー（売上の約2割）
    "574237",   # 幅が調整できるオープントゥシューズ
    "385n",     # 軽量パンプス
    "978803",   # バスクラフト モカシンローファー
    "978803h",
    "374284",   # 軽量ソフトスクエアスリッポン
    "574601",   # newmo オールウェザーストレッチスリッポン
    "960101",   # バスルーム オールウェザーレインスニーカー
    "578281",   # ボアモカシンシューズ
    "678230",   # バイカラーパンチングモカシン
]

def meta_focus_label(item_id):
    i = str(item_id).lower()
    for code in META_FOCUS_IDS:
        c = code.lower()
        if i == c or i.startswith(c + "-"):
            return "注力"
    return "通常"


def meta_stock_label(row, stock):
    if str(row.get("availability", "")).strip().lower().replace("_", " ") == "out of stock":
        return "在庫切れ"
    if not stock:
        return "不明"
    rows, buyable = stock
    if buyable == 0:
        return "在庫切れ"
    if rows >= VARIANT_MIN_ROWS and (buyable <= META_LOW_STOCK_MAX_BUYABLE or buyable / rows < META_LOW_STOCK_RATIO):
        return "在庫少"
    return "在庫あり"

# ⑤ 商品URLに付けるパラメータ（空＝付けない）
#    ChatGPT広告の流入は広告側で「utm_source=chatgpt / utm_medium=cpc」が自動で付き、GA4で計測できているため付けない。
#    ここで別の値を付けると広告側の値と重複・衝突し、GA4の集計が分かれてしまう。
CHATGPT_URL_PARAMS = ""

def add_url_params(url_str, params):
    if not url_str or not params or "utm_source=" in url_str:
        return url_str
    base, sep, frag = url_str.partition("#")
    joiner = "&" if "?" in base else "?"
    return f"{base}{joiner}{params}" + (sep + frag if sep else "")

def parse_variant_stock(page_html):
    """商品ページのHTMLから (組み合わせ数, 買える組み合わせ数) を返す。表が無ければ None"""
    m = VARIANT_TABLE_PATTERN.search(page_html or "")
    if not m:
        return None
    rows = [tr for tr in re.split(r"<tr\b", m.group(1))[1:] if "<td" in tr]
    buyable = sum(1 for tr in rows if 'name="varno_' in tr)
    return len(rows), buyable

def fetch_variant_stock(page_url):
    """商品ページ（取得済みならキャッシュ）から在庫の組み合わせを数える。失敗したら None"""
    body = fetch_product_page(page_url)
    return parse_variant_stock(body) if body else None

def low_variant_reason(stock):
    if not stock:
        return ""
    rows, buyable = stock
    if rows < VARIANT_MIN_ROWS:
        return ""
    if buyable <= VARIANT_MAX_BUYABLE or buyable / rows < VARIANT_MIN_RATIO:
        return f"買える色・サイズが少ない（{rows}通り中{buyable}通り）"
    return ""

def chatgpt_exclude_reason(row):
    """ChatGPT用フィードから外す理由を返す（外さないなら空文字）"""
    item_id = str(row.get("id", "")).strip()
    url_code = str(row.get("link", "")).split("?")[0].rstrip("/").split("/")[-1]
    for key in (item_id, url_code):
        if key in CHATGPT_EXCLUDE_IDS:
            return "個別除外: " + CHATGPT_EXCLUDE_IDS[key]
    raw_title = ITEM_TITLES.get(item_id) or row.get("title", "")
    if CHATGPT_EXCLUDE_TITLE_PATTERN.search(raw_title or ""):
        return "傘"
    if item_id not in CHATGPT_KEEP_IDS and url_code not in CHATGPT_KEEP_IDS:
        category = cg_category(cg_title(item_id, raw_title)[0])
        if category.startswith(CHATGPT_EXCLUDE_CATEGORY_PREFIXES):
            return f"カテゴリ除外（{category}）"
    if CHATGPT_EXCLUDE_OUT_OF_STOCK and str(row.get("availability", "")).strip().lower().replace("_", " ") == "out of stock":
        return "在庫切れ"
    return ""


def build_chatgpt_row(row):
    """process_row 後の行（Meta用の列名）から ChatGPT用の行を作る"""
    item_id = row.get("id", "")
    raw_title = ITEM_TITLES.get(item_id) or row.get("title", "")
    title, brand, mens = cg_title(item_id, raw_title)

    # 価格：サイトで定価を見せている商品は price=定価 / sale_price=販売価格
    price = row.get("price", "")
    sale_price = ""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([A-Z]{3})", price or "")
    if m:
        current, currency = float(m.group(1)), m.group(2)
        list_price = ITEM_LIST_PRICES.get(item_id)
        if list_price and list_price > current:
            price = f"{list_price} {currency}"
            sale_price = f"{int(current)} {currency}"
    price, sale_price = apply_page_price(item_id, row.get("link", ""), price, sale_price)

    out = {
        "item_id": item_id,
        "title": title,
        "description": cg_description(row.get("description", "")),
        "url": add_url_params(row.get("link", ""), CHATGPT_URL_PARAMS),
        "brand": brand,
        "seller_name": STORE_NAME,
        "image_url": row.get("image_link", ""),
        "additional_image_urls": row.get("additional_image_link", ""),
        "availability": str(row.get("availability", "")).strip().replace(" ", "_"),
        "price": price,
        "sale_price": sale_price,
        "condition": row.get("condition", "") or "new",
        "product_category": cg_category(title),
        "gender": "male" if mens else "female",
        "age_group": "adult",
        "gtin": row.get("gtin", ""),
        "mpn": row.get("mpn", ""),
    }

    # 洗えないブランドの最終チェック（ChatGPT用タイトルも対象）
    if is_non_washable(item_id, raw_title):
        for snippet in find_washable_claims(out["title"]):
            WASH_WARNINGS.append((item_id, ITEM_GROUPS.get(item_id, "?"), "chatgpt_title", snippet))
    return out

# ==========================================
# 3.6 Meta用フィードの仕上げ
# ==========================================
# タイトルの形（【特徴】 商品名 ブランド）は generate_pinterest.py が分解して使うため変えない。
# 直すのは ①brand ②sale_price ③タイトル本文のノイズ（※注記・キーワード羅列）だけ。
META_KEYWORD_PAREN = re.compile(r"[\(（]([^\(\)（）]*)[\)）]")

def clean_meta_title(title, has_sale_price):
    # 末尾のブランド名は、※注記の除去（末尾の「※…」を消す）に巻き込まれないよう先に外して最後に戻す
    #  例: 「…ローファー※ブラックフライデー20%OFF！返品交換不可 newmo」で newmo まで消えていた
    stripped = title.rstrip()
    tail_brand = next((b for b in BRAND_NAMES if stripped.endswith(" " + b)), "")
    if tail_brand:
        title = stripped[: -len(tail_brand)]
    t = CG_NOTE_PATTERN.sub(" ", title)

    def _paren(m):
        inner = m.group(1).strip()
        tokens = [x for x in re.split(r"[\s,、・/]+", inner) if x]
        return " " if (len(tokens) >= 3 or not inner) else m.group(0)
    t = META_KEYWORD_PAREN.sub(_paren, t)
    # 閉じカッコの無いキーワード羅列（商品名が途中で切れている）は、末尾のブランド名だけ残して外す
    m_open = re.search(r"[\(（][^\)）]*$", t)
    if m_open:
        tail = t[m_open.start():].rstrip()
        brand_tail = next((b for b in BRAND_NAMES if tail.endswith(b)), "")
        t = t[:m_open.start()] + (" " + brand_tail if brand_tail else "")
    if has_sale_price:
        # 価格欄で割引が表示されるので、商品名本文の「/セール」「●セール●」は外す（【】内のタグは残す）
        head, sep, body = t.partition("】") if t.startswith("【") else ("", "", t)
        body = re.sub(r"[/／]\s*セール|●\s*セール\s*●|セール(?=\s|$)", " ", body)
        t = head + sep + body
    t = re.sub(r"\s+", " ", t).strip()
    if tail_brand and not t.rstrip().endswith(tail_brand):
        t = f"{t.rstrip()} {tail_brand}"
    return truncate_field(t, 150)


# 説明文の先頭の品番（No.10037 / NO.174601 / 品番 12930 など）だけを外す。文中の「（No.99）」などは残す
META_LEADING_ITEM_NO = re.compile(
    r"^\s*(?:(?:№|No[\.,、]|NO[\.,、]?|品番|型番)\s*[:：]?\s*)+[0-9][0-9A-Za-z\-]*(?:\s*[/／]\s*[0-9A-Za-z\-]+)*\s*")

def strip_leading_item_no(desc):
    return META_LEADING_ITEM_NO.sub("", desc or "", count=1).strip()



# 商品ページに今出ている価格でフィードの価格を補正する（Meta用・ChatGPT用）
# futureshopの自動フィードには「スペシャルセール価格（10%OFF）」のような期間限定の値下げが載らないため、
# 毎朝読み取っている商品ページの「定価 … のところ セール価格 … 円」を優先する。
# セールが終わってページが通常価格に戻れば、翌朝の実行でフィードも戻る。
PAGE_PRICE_OVERRIDE = True
PAGE_PRICE_OVERRIDES = []   # (商品番号, 変更前, 変更後) … 実行ログ用

def apply_page_price(item_id, link, price, sale_price):
    """price / sale_price（"14300 JPY" 形式）を、商品ページの表示に合わせて返す"""
    if not PAGE_PRICE_OVERRIDE:
        return price, sale_price
    page_html = PRODUCT_PAGE_CACHE.get(str(link or "").split("?")[0])
    if not page_html:
        return price, sale_price
    reg_v, now_v = parse_page_price(page_html)
    cur = _yen(sale_price) or _yen(price)
    if not now_v or not cur or now_v == cur:
        return price, sale_price
    currency = (re.search(r"[A-Z]{3}", price or "") or re.search(r"[A-Z]{3}", "JPY")).group(0)
    base = reg_v or _yen(price)
    if base and now_v < base:
        new_price, new_sale = f"{base} {currency}", f"{now_v} {currency}"
    else:
        new_price, new_sale = f"{now_v} {currency}", ""
    if (new_price, new_sale) != (price, sale_price):
        PAGE_PRICE_OVERRIDES.append((item_id, f"{price} / {sale_price or '-'}", f"{new_price} / {new_sale or '-'}"))
    return new_price, new_sale

def build_meta_row(row):
    """process_row 後の行から Meta用の行を作る（ChatGPT用の行を作った後に呼ぶ）"""
    out = dict(row)
    item_id = row.get("id", "")
    raw_title = ITEM_TITLES.get(item_id) or row.get("title", "")
    out["brand"] = cg_brand(item_id, raw_title)[0]
    out["description"] = strip_leading_item_no(row.get("description", ""))

    out["sale_price"] = ""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([A-Z]{3})", row.get("price", "") or "")
    if m:
        current, currency = float(m.group(1)), m.group(2)
        list_price = ITEM_LIST_PRICES.get(item_id)
        if list_price and list_price > current:
            out["price"] = f"{list_price} {currency}"
            out["sale_price"] = f"{int(current)} {currency}"
    out["price"], out["sale_price"] = apply_page_price(item_id, row.get("link", ""), out["price"], out["sale_price"])

    out["title"] = clean_meta_title(row.get("title", ""), bool(out["sale_price"]))

    cg_t = cg_title(item_id, raw_title)[0]
    out["google_product_category"] = google_product_category_id(cg_category(cg_t))
    return out


# ==========================================
# 3.7 サイト内検索用インデックス（search_index.json）
# ==========================================
# 商品ページの在庫表（色×サイズ）と商品情報から、自前のサイト内検索が読むJSONを作る。
# futureshopのFTP public_html/search/search_index.json に毎朝アップロードする（update.yml）。
# 在庫切れの商品（フィードで out of stock・または全色全サイズ在庫切れ）は入れない。
search_index_file = "search_index.json"
SEARCH_DESC_MAX = 200          # 説明文は検索に使う先頭だけ（JSONを軽くするため）
VARIANT_STATUS_PATTERN = re.compile(r"\s*/\s*(在庫切れ|△?残りわずか|×|△|○|予約.*|入荷待ち.*)\s*$")

SIZE_LABEL_PATTERN = re.compile(
    r"^(?:\d{2}(?:\.\d)?\s*(?:cm|センチ)?|(?:SS|S|M|L|LL|3L|F|FREE|フリー)(?:\s*[\(（].*[\)）])?)$", re.I)
COLOR_WRAPPER_PATTERN = re.compile(r"^【\s*(?:color|カラー|色)\s*[:：]\s*(.*?)】$", re.I)

def clean_variant_label(text):
    """在庫表の表記をそろえる：全角/半角（NFKC）、分離した濁点の結合、【color:○○】の外枠、先頭の色番号（50.）"""
    t = unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", text or ""))).strip()
    t = unicodedata.normalize("NFC", re.sub(r"\s?([゙゚])", r"\1", t))
    m = COLOR_WRAPPER_PATTERN.match(t)
    if m:
        t = m.group(1).strip()
    t = re.sub(r"^\d{1,3}\.(?=\D)", "", t)
    t = re.sub(r"^(\d{2})\.0(?=\s*cm)", r"\1", t)     # 25.0cm → 25cm
    return t.strip()

def is_size_label(text):
    return bool(SIZE_LABEL_PATTERN.match(text or ""))

def parse_variants(page_html):
    """商品ページの在庫表から [[サイズ, 色, 状態], ...] を返す。状態 0=在庫切れ 1=在庫あり 2=残りわずか。
    表の左列（th）は空欄なら上の行と同じ。左列がサイズ・右列が色のことが多いが、
    左列が【color:ブラック】・右列がサイズの商品もあるので、サイズらしい方をサイズとして扱う。表が無ければ None"""
    m = VARIANT_TABLE_PATTERN.search(page_html or "")
    if not m:
        return None
    out, left = [], ""
    for tr in re.split(r"<tr\b", m.group(1))[1:]:
        th = re.search(r"<th[^>]*>(.*?)</th>", tr, re.S)
        td = re.search(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if not td:
            continue
        if th and clean_variant_label(th.group(1)):
            left = clean_variant_label(th.group(1))
        right_raw = unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", td.group(1)))).strip()
        sm = VARIANT_STATUS_PATTERN.search(right_raw)
        right = clean_variant_label(right_raw[:sm.start()] if sm else right_raw)
        if 'name="varno_' in tr:
            status = 2 if (sm and "残り" in sm.group(1)) else 1
        else:
            status = 0
        size, color = left, right
        if is_size_label(right) and not is_size_label(left):
            size, color = right, left
        out.append([size, color, status])
    return out

MEMBER_PRICE_PATTERN = re.compile(r'class="FS2_special_members_price".*?class="itemPrice">\s*([\d,]+)\s*円', re.S)

def parse_member_price(page_html):
    """商品ページの「会員特別価格」（会員ログインで適用される価格）。無ければ None"""
    m = MEMBER_PRICE_PATTERN.search(page_html or "")
    return int(m.group(1).replace(",", "")) if m else None

REVIEW_COUNT_PATTERN = re.compile(r'class="FS2_ReviewButton_textLink">\s*\((\d+)件\)')
REVIEW_AVG_PATTERN = re.compile(r'class="FS2_ReviewEditAverage".*?<b[^>]*>\s*([\d.]+)\s*</b>', re.S)

def parse_review(page_html):
    """商品ページのレビュー件数と平均評価。無ければ (0, None)"""
    m = REVIEW_COUNT_PATTERN.search(page_html or "")
    n = int(m.group(1)) if m else 0
    a = REVIEW_AVG_PATTERN.search(page_html or "") if n else None
    try:
        return n, (round(float(a.group(1)), 2) if a else None)
    except ValueError:
        return n, None

HEEL_PATTERN = re.compile(r'\[ヒール(?:高さ|高)\]\s*</th>\s*<td[^>]*>(.*?)</td>', re.S)

def parse_heel(page_html):
    """商品ページの仕様表「[ヒール高さ] 約2.5cm」の数字（cm）。インヒールの補足は無視して最初の数字。無ければ None"""
    m = HEEL_PATTERN.search(page_html or "")
    if not m:
        return None
    v = unicodedata.normalize("NFKC", re.sub(r"<[^>]+>", " ", m.group(1)))
    n = re.search(r"(\d+(?:\.\d+)?)\s*(?:cm|センチ)", v)
    try:
        return float(n.group(1)) if n and float(n.group(1)) < 20 else None
    except ValueError:
        return None

PAGE_PRICE_AREA = re.compile(r'class="FS2_itemPrice_area">(.*?)</div>', re.S)

def parse_page_price(page_html):
    """商品ページに今出ている（定価, 販売価格）。読めなければ (None, None)。
    フィードに載らない値下げ（例：BF後の「スペシャルセール10%OFF」）もここで拾う"""
    m = PAGE_PRICE_AREA.search(page_html or "")
    if not m:
        return None, None
    area = re.sub(r"<[^>]+>", " ", m.group(1))
    reg = re.search(r"定価\s*([\d,]+)\s*円", area)
    now = re.search(r'([\d,]+)\s*円\s*(?:\(税込\)|（税込）)', area) or re.findall(r"([\d,]+)\s*円", area)
    now_v = int((now.group(1) if hasattr(now, "group") else now[-1]).replace(",", "")) if now else None
    reg_v = int(reg.group(1).replace(",", "")) if reg else None
    return reg_v, now_v

PAGE_TITLE_PATTERN = re.compile(r'<h1 class="itemTitle">(.*?)</h1>', re.S)

def parse_page_title(page_html):
    """商品ページに今出ている商品名（キャッチコピー込み）。
    goods_*.csv の商品名は古いことがあるので、「ブラックフライデー」などの最新の文言はここから拾う"""
    m = PAGE_TITLE_PATTERN.search(page_html or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""

PAGE_KEYWORDS_PATTERN = re.compile(r'<meta\s+name="keywords"\s+content="([^"]*)"', re.I)

def parse_page_keywords(page_html):
    """商品ページに出ている「キーワード」欄（meta keywords）。読めなければ None"""
    m = PAGE_KEYWORDS_PATTERN.search(page_html or "")
    return html.unescape(m.group(1)).replace(",", " ").strip() if m else None

def _yen(value):
    m = re.match(r"\s*(\d+)", value or "")
    return int(m.group(1)) if m else None


# サイト内検索の絞り込み用「特徴」。商品名（【】の特徴タグを含むフィード用タイトル）から判定する。
# 説明文まで見ると「幅広の方に」などの言い回しで誤判定するため、説明文を使うのはワイズと「洗える」だけ。
SEARCH_FEATURES = [
    ("幅広", re.compile(r"幅広|ワイド")),
    ("甲高", re.compile(r"甲高")),
    ("軽量", re.compile(r"軽量|軽い")),
    ("柔らかい", re.compile(r"柔らか")),
    ("痛くない", re.compile(r"痛くない")),
    ("ムレない", re.compile(r"ムレない|蒸れない|ムレにくい")),
    ("撥水・防水", re.compile(r"撥水|はっ水|防水|オールウェザー")),
]
WIDTH_PATTERN = re.compile(r"(?<![0-9A-Z])([234])E(?![A-Z])")

# 足の形に関する特徴。靴以外（バッグ・傘など）には付けない
# （キーワード欄に靴用の語がそのまま入っている商品があるため。例: リュック 235651 の「3E,幅広,甲高」）
FOOT_ONLY_FEATURES = {"幅広", "甲高", "痛くない", "ムレない", "2E", "3E", "4E"}

def search_features(item_id, titles_text, desc_text, category=""):
    t = unicodedata.normalize("NFKC", titles_text)
    d = unicodedata.normalize("NFKC", re.sub(r"<[^>]+>", " ", desc_text or ""))
    feats = [name for name, pat in SEARCH_FEATURES if pat.search(t)]
    # ワイズ（2E/3E/4E）は商品名と説明文から
    for w in sorted(set(WIDTH_PATTERN.findall(t + " " + d))):
        feats.append(f"{w}E")
    # 洗える：洗えないブランドは付けない。否定（洗えません等）・インソールだけの話は除く
    if not is_non_washable(item_id, titles_text):
        washable = "洗える" in t
        for m in BODY_WASH_PATTERN.finditer(d):
            if not WASHABLE_NEGATION_PATTERN.search(d[m.end():m.end() + 20]):
                washable = True
                break
        if washable:
            feats.append("洗える")
    if category and not category.startswith("靴"):
        feats = [f for f in feats if f not in FOOT_ONLY_FEATURES]
    return feats

def season_label(title_text):
    """フィード用タイトルの新作表記を「2026秋冬新作」「2027春夏新作」「2026新作」の形にそろえる（無ければ空）。
    表記の切り替え・削除は apply_label_rules が日付で済ませているので、ここは今の表記を読むだけ。"""
    m = SEASON_LABEL_PATTERN.search(unicodedata.normalize("NFKC", title_text or ""))
    if not m:
        return ""
    year = m.group(1)
    season = (m.group(2) or "").upper()
    if season in SPRING_SUMMER:
        return f"{year}春夏新作"
    if season:
        return f"{year}秋冬新作"
    return f"{year}新作"

def build_search_entry(row, meta_row):
    item_id = row.get("id", "")
    link = str(row.get("link", "")).split("?")[0]
    if str(row.get("availability", "")).strip().lower().replace("_", " ") == "out of stock":
        return None
    variants = None
    page_html = PRODUCT_PAGE_CACHE.get(link)
    if page_html:
        variants = parse_variants(page_html)
        if variants and not any(v[2] for v in variants):
            return None          # 全色・全サイズ在庫切れ
    raw_title = ITEM_TITLES.get(item_id) or row.get("title", "")
    title, brand, _mens = cg_title(item_id, raw_title)
    brand_label = cg_brand(item_id, raw_title)[1]
    price, sale = _yen(meta_row.get("price")), _yen(meta_row.get("sale_price"))
    # 価格は商品ページに今出ている値を優先（フィードは値下げが遅れて反映されたり、載らなかったりする）
    page_reg, page_now = parse_page_price(page_html)
    if page_now:
        if page_reg and page_now < page_reg:
            price, sale = page_reg, page_now
        else:
            price, sale = page_reg or page_now, None
    meta_title = meta_row.get("title", "")
    # キーワード欄は商品ページの最新の内容を使う（読めないときだけ goods_*.csv の値）
    page_keywords = parse_page_keywords(page_html)
    keywords = " ".join(filter(None, [
        raw_title, parse_page_title(page_html), meta_row.get("title", ""), page_keywords if page_keywords is not None else ITEM_KEYWORDS.get(item_id, "").replace(",", " "),
        brand_label, item_id,
    ]))
    return {
        "id": item_id,
        "t": title,
        "b": brand_label,
        "c": cg_category(title),
        "u": link,
        # 画像：フィードの画像が空（登録直後の新商品など）なら、商品ページの og:image
        "i": (str(row.get("image_link", "")) or _meta(page_html, "og:image")).split("?")[0],
        "p": price,                       # 定価（セールでなければ販売価格）
        "s": sale,                        # セール価格（無ければ null）
        "k": " ".join(dict.fromkeys(unicodedata.normalize("NFKC", html.unescape(keywords)).split())),  # 重複語は1回に
        "d": truncate_field(row.get("description", ""), SEARCH_DESC_MAX),
        "v": [v for v in (variants or []) if v[2]],   # 買える色・サイズだけ
        "f": search_features(item_id, f"{raw_title} {meta_title}", f"{row.get('description', '')} {ITEM_DESCRIPTIONS.get(item_id, '')}", cg_category(title)),
        "n": season_label(meta_title),            # 新作表記（季節つきならサムネにアイコン）
        "nc": "新色" in meta_title,               # 新色
        "mp": parse_member_price(page_html),      # 会員特別価格（ログインで適用。無ければ null）
        "rc": parse_review(page_html)[0],         # レビュー件数
        "ra": parse_review(page_html)[1],         # レビューの平均評価（件数0なら null）
        "hh": parse_heel(page_html),              # ヒールの高さ（cm。仕様表に無ければ null）
    }

# 出来上がったデータがこれより少なければ、何かの失敗（フィードの取得・商品ページの読み込み）とみなし、
# 検索データを作らない（＝前回のデータをサイトに残す）
SEARCH_MIN_ITEMS = 100           # 在庫ありの商品数
SEARCH_MIN_VARIANT_RATIO = 0.8   # 色・サイズの在庫表が読めた商品の割合

SITEMAP_URL = "https://www.bath-ec.com/sitemap.xml"
SUPPLEMENT_MAX = 80   # 補完する商品数の上限（サイトへのアクセスを増やしすぎないため）

def _meta(page_html, prop, attr="property"):
    m = re.search(rf'<meta\s+{attr}="{re.escape(prop)}"\s+content="([^"]*)"', page_html or "")
    return html.unescape(m.group(1)).strip() if m else ""

def supplement_search_entries(feed_ids):
    """フィードに無い公開商品（管理画面で「他社サービスに公開」を外した商品）を、サイトマップと商品ページから補う。
    広告用のフィードには載せず、サイト内検索にだけ出す"""
    try:
        req = urllib.request.Request(SITEMAP_URL, headers={"User-Agent": "Mozilla/5.0 (bath-feed-updater)"})
        with urllib.request.urlopen(req, timeout=20) as res:
            xml = res.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"::warning title=サイト内検索 補完::サイトマップを読めませんでした（{e}）。補完せずに進めます")
        return []
    have = {str(i).lower() for i in feed_ids}
    urls = []
    for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
        m = re.match(r"https?://www\.bath-ec\.com/fs/bath/([^/?#]+)$", u)
        if m and not m.group(1).endswith(".html") and m.group(1).lower() not in have:
            urls.append(u)
    urls = list(dict.fromkeys(urls))[:SUPPLEMENT_MAX]
    if not urls:
        return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        pages = list(ex.map(fetch_product_page, urls))
    out = []
    for u, page in zip(urls, pages):
        if not page:
            continue
        item_id = u.rstrip("/").split("/")[-1]
        og_title = _meta(page, "og:title")
        now_price = None
        m = re.search(r'class="FS2_itemPrice_area".*?class="itemPrice">\s*([\d,]+)\s*円', page, re.S)
        if m:
            now_price = int(m.group(1).replace(",", ""))
        regular = ITEM_REGULAR_PRICES.get(item_id.lower())
        if regular and now_price and now_price < regular:
            price, sale = regular, now_price
        else:
            price, sale = now_price or regular, None
        row = {"id": item_id, "link": u, "title": og_title, "description": _meta(page, "description", "name"),
               "image_link": _meta(page, "og:image"), "availability": "in stock"}
        meta_row = {"title": og_title, "price": f"{price} JPY" if price else "", "sale_price": f"{sale} JPY" if sale else ""}
        e = build_search_entry(row, meta_row)
        if e and e["v"]:                 # 在庫表が読めて、買える色・サイズがあるものだけ
            out.append(e)
    return out

def write_search_index(processed_rows, meta_rows):
    import json
    items, oos = [], []
    for r, m in zip(processed_rows, meta_rows):
        e = build_search_entry(r, m)
        if e:
            items.append(e)
        elif r.get("id"):
            # 在庫切れ・入荷前の商品（検索結果には出さない）。品番ぴったりで0件のときに「在庫がありません」と商品ページを案内する用
            try:
                t = cg_title(r["id"], ITEM_TITLES.get(r["id"]) or r.get("title", ""))[0]
            except Exception:
                t = str(r.get("title", ""))
            oos.append({"id": r["id"], "t": t, "u": str(r.get("link", "")).split("?")[0]})
    try:
        extra = supplement_search_entries([r.get("id", "") for r in processed_rows])
        if extra:
            print(f"サイト内検索：フィードに無い公開商品を補いました {len(extra)}商品 {[e['id'] for e in extra]}")
        items += extra
    except Exception as e:
        print(f"::warning title=サイト内検索 補完::{e}")
    with_v = sum(1 for e in items if e["v"])
    if len(items) < SEARCH_MIN_ITEMS or with_v < len(items) * SEARCH_MIN_VARIANT_RATIO:
        if os.path.exists(search_index_file):
            os.remove(search_index_file)
        print(f"::warning title=サイト内検索::データが不完全なため更新しませんでした（{len(items)}商品 / 色・サイズあり {with_v}商品）。"
              "サイトには前回のデータが残ります")
        return
    in_ids = {e["id"] for e in items}
    oos = [o for o in oos if o["id"] not in in_ids]
    data = {"updated": datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M"), "items": items, "oos": oos}
    with open(search_index_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"サイト内検索用インデックスを出力しました: {search_index_file}（{len(items)}商品 / 色・サイズあり {with_v}商品 / 在庫切れの案内用 {len(oos)}商品）")

# ==========================================
# 4. メイン処理
# ==========================================
def main():
    print("フィードのダウンロードと追加画像の自動探索を開始します...")
    print("（並列処理モード：高速化バージョン）")
    
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req) as response:
        content = response.read().decode('utf-8-sig')
        
    timestamp = int(time.time())
    reader = csv.DictReader(content.splitlines())
    fieldnames = list(reader.fieldnames)
    
    if "additional_image_link" not in fieldnames:
        fieldnames.append("additional_image_link")
        
    rows = list(reader)
    
    processed_rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
        processed_rows = list(executor.map(lambda r: process_row(r, timestamp), rows))
        
    # ChatGPT用の行を先に作る（Meta用の仕上げで price を書き換える前の値を使うため）
    # 色・サイズごとの在庫を商品ページから読み取る（ChatGPT用の除外と Meta用の custom_label で共用）
    stocks = [None] * len(processed_rows)
    targets = [i for i, r in enumerate(processed_rows)
               if str(r.get("availability", "")).strip().lower().replace("_", " ") != "out of stock"]
    if targets:
        print(f"商品ページから色・サイズ別の在庫を確認します（{len(targets)}商品）...")
        urls = [str(processed_rows[i].get("link", "")).split("?")[0] for i in targets]
        with concurrent.futures.ThreadPoolExecutor(max_workers=VARIANT_FETCH_WORKERS) as executor:
            for i, st in zip(targets, executor.map(fetch_variant_stock, urls)):
                stocks[i] = st
        ok = sum(1 for i in targets if stocks[i])
        print(f"  在庫表を読み取れた商品: {ok} / {len(targets)}")
        if ok < len(targets) * 0.5:
            print("::warning title=在庫の自動判定::商品ページの在庫表を半数以上読み取れませんでした（サイト構成の変更やアクセス制限の可能性）。在庫による除外・ラベルは読み取れた商品だけに適用しています。")

    # メイン画像が無い商品（大量に出たときは確認の失敗とみなして外さない）
    no_image = dict(NO_IMAGE_ITEMS)
    if processed_rows and len(no_image) > max(5, len(processed_rows) * NO_IMAGE_MAX_RATIO):
        print(f"::warning title=画像の確認::メイン画像が開けない商品が {len(no_image)} 件と多すぎるため、画像サーバーの一時的な不調とみなし、画像URLが空の商品以外は除外していません。")
        no_image = {k: v for k, v in no_image.items() if v.startswith("画像URLが空")}

    chatgpt_rows, chatgpt_excluded = [], []
    for row, stock in zip(processed_rows, stocks):
        reason = ("画像未登録: " + no_image[row.get("id", "")]) if row.get("id", "") in no_image else ""
        reason = reason or chatgpt_exclude_reason(row)
        if not reason and CHATGPT_EXCLUDE_LOW_VARIANT_STOCK:
            reason = low_variant_reason(stock)
        if reason:
            chatgpt_excluded.append((row.get("id", ""), reason))
        else:
            chatgpt_rows.append(build_chatgpt_row(row))

    # Facebook用フィードの保存（brand / sale_price / タイトルのノイズを仕上げる）
    meta_rows, meta_marked_oos = [], []
    for row, stock in zip(processed_rows, stocks):
        m_row = build_meta_row(row)
        m_row[META_STOCK_LABEL_FIELD] = meta_stock_label(row, stock)
        m_row[META_FOCUS_LABEL_FIELD] = meta_focus_label(row.get("id", ""))
        if (META_MARK_LOW_VARIANT_OUT_OF_STOCK and low_variant_reason(stock)
                and str(m_row.get("availability", "")).strip().lower() != "out of stock"):
            m_row["availability"] = "out of stock"
            m_row[META_STOCK_LABEL_FIELD] = "在庫切れ"
            meta_marked_oos.append((m_row.get("id", ""), low_variant_reason(stock)))
        meta_rows.append(m_row)
    meta_fieldnames = fieldnames + [f for f in ("brand", "sale_price", META_STOCK_LABEL_FIELD, META_FOCUS_LABEL_FIELD, "google_product_category") if f not in fieldnames]
    label_counts = {}
    for m_row in meta_rows:
        label_counts[m_row[META_STOCK_LABEL_FIELD]] = label_counts.get(m_row[META_STOCK_LABEL_FIELD], 0) + 1
    print(f"Facebook用 {META_STOCK_LABEL_FIELD}（在庫の状態）: {label_counts}")
    print(f"Facebook用 在庫が極端に少ないため売り切れ扱いにした商品: {len(meta_marked_oos)}商品")
    for item_id, reason in meta_marked_oos:
        print(f"  - 売り切れ扱い {item_id}: {reason}")
    focus = [m["id"] for m in meta_rows if m[META_FOCUS_LABEL_FIELD] == "注力"]
    print(f"Facebook用 {META_FOCUS_LABEL_FIELD}（注力）: {len(focus)}商品 {focus}")
    seen_price = {}
    for item_id, before, after in PAGE_PRICE_OVERRIDES:
        seen_price.setdefault(item_id, (before, after))
    print(f"商品ページの価格に合わせて補正した商品（セール価格など）: {len(seen_price)}商品")
    for item_id, (before, after) in seen_price.items():
        print(f"  - 価格補正 {item_id}: {before} → {after}")
    with open(output_file, "w", encoding="utf-8", newline="") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=meta_fieldnames)
        writer.writeheader()
        # 画像未登録はFacebook用に書き出さない（Criteo・Pinterestにも載らない）。
        # meta_rows 自体は processed_rows と1行ずつ対応させたまま（サイト内検索の作成で使うため）
        writer.writerows([m for m in meta_rows if m.get("id", "") not in no_image])

    print(f"Facebook用フィードを出力しました: {output_file}")

    # サイト内検索用インデックス（失敗してもフィードの更新は止めない）
    try:
        write_search_index(processed_rows, meta_rows)
    except Exception as e:
        print(f"::warning title=サイト内検索インデックス::作成に失敗しました: {e}")

    # ChatGPT用フィードの保存

    with open(chatgpt_output_file, "w", encoding="utf-8", newline="") as outfile_chatgpt:
        writer_chatgpt = csv.DictWriter(outfile_chatgpt, fieldnames=CHATGPT_FIELDNAMES)
        writer_chatgpt.writeheader()
        writer_chatgpt.writerows(chatgpt_rows)
        
    print(f"ChatGPT用フィードを出力しました: {chatgpt_output_file}（{len(chatgpt_rows)}商品 / 除外 {len(chatgpt_excluded)}商品）")
    for item_id, reason in chatgpt_excluded:
        print(f"  - 除外 {item_id}: {reason}")
    new_no_image = write_no_image_alert(no_image, {r.get("id", ""): r for r in processed_rows})
    if new_no_image:
        print(f"画像未登録のメール：新しく見つかった {len(new_no_image)} 件を知らせます")
    if no_image:
        print(f"\n[要確認] メイン画像が未登録のため、Facebook用・ChatGPT用から外した商品: {len(no_image)}件（画像を登録すれば翌朝から載ります）")
        for item_id, why in no_image.items():
            print(f"::warning title=画像未登録 {item_id}::{why} → フィードから除外しました。futureshopで画像を登録してください。")
    if WASH_WARNINGS:
        print(f"\n[要確認] 洗えないブランドの商品に「洗える」系の表現が {len(WASH_WARNINGS)} 件あります。futureshop管理画面で修正してください。")
        for item_id, group, field, snippet in WASH_WARNINGS:
            print(f"::warning title=洗えないブランド {item_id}::{group} / {field}: …{snippet}…")
    else:
        print("洗えないブランドのチェック：問題なし")

    print("全処理が完了しました！")

if __name__ == '__main__':
    main()
