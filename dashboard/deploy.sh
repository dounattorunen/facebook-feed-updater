#!/bin/bash
# 売上ダッシュボードを bath.co.jp/sales/ にアップする（GitHub Actions から実行）
#  1) 先に .htaccess（会社の固定IP または ID・パスワード）と .htpasswd を置き、
#  2) 守られていることを確かめてから、3) データ（data.json）と画面をアップする。
# 守られていることが確かめられないときは、データをアップせずに止める（サーバー上の data.json も消す）。
# このリポジトリは公開なので、サーバーのパスや数字はログに出さない。
set -euo pipefail
: "${CORP_FTP_SERVER:?}" "${CORP_FTP_USERNAME:?}" "${CORP_FTP_PASSWORD:?}" "${DASH_USER:?}" "${DASH_PASSWORD:?}"
SITE_DIR="${1:?site dir}"          # index.html / chart.umd.min.js / data.json があるフォルダ
DIR=sales
URL="https://www.bath.co.jp/$DIR/"
FTP="ftp://$CORP_FTP_SERVER"
AUTH="$CORP_FTP_USERNAME:$CORP_FTP_PASSWORD"
W=$(mktemp -d)

# bath.co.jp は中間証明書を送ってこないので、発行元（FujiSSL）の中間証明書を足して検証する
curl -sS --fail http://crt.sectigo.com/FujiSSLRSADomainValidationSecureServerCA2.crt -o "$W/inter.der"
openssl x509 -inform DER -in "$W/inter.der" -out "$W/inter.pem"
cat /etc/ssl/certs/ca-certificates.crt "$W/inter.pem" > "$W/ca.pem"
up() { curl -sS --fail --ssl-reqd --cacert "$W/ca.pem" --ftp-create-dirs -T "$1" "$FTP/$DIR/$2" --user "$AUTH"; }
del() { curl -sS --ssl-reqd --cacert "$W/ca.pem" "$FTP/" --user "$AUTH" -Q "DELE $DIR/$1" -o /dev/null 2>/dev/null || true; }
code() { curl -s -o /dev/null -w '%{http_code}' --cacert "$W/ca.pem" "$@"; }

# サーバー上のフォルダの絶対パスを調べる（.htaccess の AuthUserFile に必要）。調べたらすぐ消す
printf '<?php echo __DIR__;' > "$W/p.php"
up "$W/p.php" "_p$$.php"
ABS=$(curl -s --cacert "$W/ca.pem" -u "$DASH_USER:$DASH_PASSWORD" "${URL}_p$$.php" || true)
del "_p$$.php"
case "$ABS" in /*) echo "::add-mask::$ABS" ;; *) echo "フォルダの場所を調べられませんでした"; exit 1 ;; esac

# .htpasswd（パスワードは暗号化した形で置く）
printf '%s:%s\n' "$DASH_USER" "$(openssl passwd -apr1 "$DASH_PASSWORD")" > "$W/htpasswd"

write_htaccess() {   # $1 = 24（Apache 2.4 の書き方）/ 22（古い書き方）
  {
    echo "# 売上ダッシュボード：会社の固定IPからはそのまま、それ以外は ID・パスワードで見られる（GitHub Actions が自動で置く）"
    echo "AuthType Basic"
    echo "AuthName \"Sales Dashboard\""
    echo "AuthUserFile $ABS/.htpasswd"
    if [ "$1" = 24 ]; then
      echo "<RequireAny>"
      [ -n "${OFFICE_IP:-}" ] && echo "  Require ip $OFFICE_IP"
      echo "  Require valid-user"
      echo "</RequireAny>"
      echo "<Files ~ \"^\\.ht\">"
      echo "  Require all denied"
      echo "</Files>"
    else
      echo "Order deny,allow"
      echo "Deny from all"
      [ -n "${OFFICE_IP:-}" ] && echo "Allow from $OFFICE_IP"
      echo "Require valid-user"
      echo "Satisfy any"
      echo "<Files ~ \"^\\.ht\">"
      echo "  Order allow,deny"
      echo "  Deny from all"
      echo "  Satisfy all"
      echo "</Files>"
    fi
  } > "$W/htaccess"
}
check() {   # パスワードなし→401、正しいパスワード→200、.htpasswd→403/404 になっているか
  local a b c
  a=$(code "${URL}_check.html"); b=$(code -u "$DASH_USER:$DASH_PASSWORD" "${URL}_check.html"); c=$(code -u "$DASH_USER:$DASH_PASSWORD" "${URL}.htpasswd")
  echo "確認：パスワードなし=$a / パスワードあり=$b / .htpasswd=$c"
  [ "$a" = 401 ] && [ "$b" = 200 ] && { [ "$c" = 403 ] || [ "$c" = 404 ]; }
}

# まず守りを置く（確認用の空のページ _check.html で確かめる）
printf '<!DOCTYPE html><meta charset="utf-8"><meta name="robots" content="noindex"><p>準備中</p>' > "$W/placeholder.html"
up "$W/htpasswd" ".htpasswd"
write_htaccess 24; up "$W/htaccess" ".htaccess"
OK=0
up "$W/placeholder.html" "_check.html"
if check; then OK=1; else
  echo "Apache 2.4 の書き方で守れなかったので、古い書き方で置き直します"
  write_htaccess 22; up "$W/htaccess" ".htaccess"
  check && OK=1
fi
if [ "$OK" != 1 ]; then
  del "_check.html"
  echo "アクセス制限を確かめられないため、データはアップしません"
  del "data.json"
  exit 1
fi

# 守られていることを確かめたので、画面とデータを置く
up "$SITE_DIR/chart.umd.min.js" "chart.umd.min.js"
up "$SITE_DIR/data.json" "data.json"
[ -f "$SITE_DIR/ga.json" ] && up "$SITE_DIR/ga.json" "ga.json"   # GA を取れなかった回は前回のまま
up "$SITE_DIR/ga.html" "ga.html"
up "$SITE_DIR/index.html" "index.html"
check
del "_check.html"
echo "アップしました：$URL"
