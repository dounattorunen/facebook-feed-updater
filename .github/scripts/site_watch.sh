#!/bin/bash
# bath-ec.com の見張り（GitHub Actions から1時間ごとに実行）
#  1) 主要ファイルをFTPで取得し、前回と変わっていたら changed/ に保存（Artifactとして90日保管）
#     ファイルが消えた・急に小さくなったら警告
#  2) トップと主要LPを開いて、壊れていたら警告
# 警告は alerts.txt に書き、ワークフロー側でIssue（＝登録メールに通知）を作る
set -u
STATE=watch_state; CHG=changed; mkdir -p "$STATE" "$CHG"; : > alerts.txt
FTP="ftp://${FTP_SERVER}/public_html"
alert(){ echo "- $1" >> alerts.txt; echo "::warning title=見張り::$1"; }

TARGETS="index.html
common/header.html
common/footer.html
common/css/style.css
common/css/module.css
common/js/func.js
common/js/item_alt.js
common/js/line_idlink.js
common/js/succ_link.js
common/js/product-ld.js
common/member_banner.html
gaihanboshi/index.html
habahiro/index.html
teiban/index.html
pumps/index.html
boots/index.html
rain/index.html
ballet/index.html
travel/index.html
sandal/index.html
feature/index.html
line/index.html
newmo/index.html
ranking/index.html
newitem/index.html
review/index.html
point/index.html
koukan/index.html
shinki/index.html
shinki/otoku.html
sale/index.html
supersale/index.html
column/index.html
column/column01_gaihanboshi.html
column/column02_nioitaisaku.html
column/column03_sanpo.html
column/column04_pumps.html
column/column05_moccasin.html
column/column06_sandal.html
sitemap.xml"

ok=0; changed=0
while read -r p; do
  [ -z "$p" ] && continue
  tmp=$(mktemp)
  if ! curl -sS --fail --connect-timeout 30 --max-time 60 --retry 3 --retry-delay 10 \
       "$FTP/$p" --user "${FTP_USERNAME}:${FTP_PASSWORD}" -o "$tmp" 2>/dev/null; then
    if [ -f "$STATE/$p.size" ]; then alert "$p がサーバーから消えたか、取得できません"; fi
    rm -f "$tmp"; continue
  fi
  ok=$((ok+1))
  size=$(stat -c %s "$tmp"); sum=$(sha256sum "$tmp" | cut -d' ' -f1)
  mkdir -p "$STATE/$(dirname "$p")"
  prev_sum=$(cat "$STATE/$p.sha" 2>/dev/null || true); prev_size=$(cat "$STATE/$p.size" 2>/dev/null || echo 0)
  if [ "$sum" != "$prev_sum" ]; then
    mkdir -p "$CHG/$(dirname "$p")"; cp "$tmp" "$CHG/$p"; changed=$((changed+1))
    echo "変更あり: $p ($prev_size → $size)"
    if [ "$prev_size" -gt 2000 ] && [ "$size" -lt $((prev_size / 2)) ]; then
      alert "$p が急に小さくなりました（${prev_size} → ${size} バイト）"
    fi
  fi
  echo "$sum" > "$STATE/$p.sha"; echo "$size" > "$STATE/$p.size"
  rm -f "$tmp"
done <<< "$TARGETS"
[ "$ok" -eq 0 ] && alert "FTPからファイルを1つも取得できませんでした（接続の問題の可能性）"
echo "changed=$changed" >> "$GITHUB_OUTPUT"

check(){ # url 最小文字数 含むべき文字
  local url="$1" min="$2" must="$3" body code
  body=$(curl -s --connect-timeout 20 -m 60 --retry 2 -A "bath-site-watch" -w '\n%{http_code}' "${url}?watch=$(date +%s)") || { alert "${url} を開けません"; return; }
  code=$(printf '%s' "$body" | tail -n1); body=$(printf '%s' "$body" | sed '$d')
  if [ "$code" != "200" ]; then alert "${url} がエラー（${code}）"; return; fi
  if [ "${#body}" -lt "$min" ]; then alert "${url} の中身が少なすぎます（${#body}文字）"; return; fi
  [[ "$body" == *"${must}"* ]] || alert "${url} に「${must}」が見つかりません"
}
check "https://www.bath-ec.com/" 20000 "バスオンラインショップ"
check "https://www.bath-ec.com/" 20000 "ranking/ranking.js"  # トップのランキング自動更新が消えていないか
for p in gaihanboshi habahiro teiban pumps boots rain travel feature; do
  check "https://www.bath-ec.com/$p/" 8000 "バスオンラインショップ"
done

if [ -s alerts.txt ]; then echo "alert=true" >> "$GITHUB_OUTPUT"; else echo "alert=false" >> "$GITHUB_OUTPUT"; fi
cat alerts.txt
