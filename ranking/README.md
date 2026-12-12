# bath-ranking（人気ランキング 自動更新）

毎週月曜 朝6:10 に、ネクストエンジンの受注から人気ランキングを作り、bath-ec.com に反映します。

| 仕組み | 内容 |
|---|---|
| 集計 | 直近28日（前日まで）／ 受注の商品コードはサイトの商品ページの品番にまとめる（サイト内検索と共通ルール）／ 楽天市場店・Yahoo!店・本店 ／ 定価の75%以上で売れた明細 ／ 売価<定価の商品と品番に sale を含む商品は除外 |
| 出力 | `ranking.json`（順位・商品名・画像・価格・リンクのみ。売上金額や点数は入れない） |
| 反映 | FTP で `/public_html/ranking/ranking.json` と `ranking.js` を上書き。トップページと /ranking/ が JS で読み込んで表示 |
| トークン延命 | 毎日 3:17 に API を1回呼ぶ（refresh_token が3日で切れるため）。APIの接続・受注取得は共通部品 `ne_common/` を使用 |
| API回数 | 月40回前後（無料枠 月1,000回） |

条件は `config.yaml`、タグ・レビュー・表示名は `product_info.json` で変更できます（push すると次回から反映）。

## 初回の設定
1. 既存リポジトリ `dounattorunen/facebook-feed-updater` に、このフォルダの中身を `ranking/` として、`.github/workflows/` の2ファイルをリポジトリ直下の `.github/workflows/` に追加（既存の Pinterest 用ワークフローはそのまま）
2. リポジトリの Settings → Secrets and variables → Actions に登録
   - `FTP_SERVER` / `FTP_USERNAME` / `FTP_PASSWORD` … 登録済み（Pinterest フィードと共用）
   - `GH_PAT` … GitHub の Fine-grained token（このリポジトリのみ・権限 **Secrets: Read and write**）
3. Mac で `brew install gh` → `gh auth login`
4. ネクストエンジンのマイアプリ「データ連携API（2389641）」を起動 → ne-auth ページの「URLをコピー」
5. ターミナルで `python3 setup_github_tokens.py` を実行し、URLを貼り付け
6. Actions →「ネクストエンジン トークン延命」→ Run workflow（緑になればOK）
7. Actions →「人気ランキング更新」→ Run workflow（`ranking.json` と `ranking.js` がアップされる）
8. サイト側の変更（下記）をアップ

## サイト側の変更（1回だけ）
`site/patched/` に変更済みのファイルがありますが、**アップ直前に最新を取り込んで、次の2か所だけ手で直す**のが安全です（他の担当者の更新を消さないため）。

- トップページ `index.html`
  - `<ul class="itemlist02 slider">` → `<ul class="itemlist02 slider" id="top-ranking">`
  - `</body>` の直前に `<script src="https://www.bath-ec.com/ranking/ranking.js" defer></script>`
- `/ranking/index.html`
  - 1つ目の `<script type="application/ld+json">`（ItemList）→ `<script type="application/ld+json" id="rk-itemlist-ld">`
  - `</body>` の直前に同じ `<script ...ranking.js...>`

JSが読み込めなかったときは、HTMLに書いてある今の内容がそのまま表示されます。

## トラブル時
- **「ネクストエンジン トークン延命」が失敗した（メールが届く）** → 3日以内に手順4〜6をやり直す
- **新しくランクインした商品にタグ・レビューが出ない** → `product_info.json` にその商品を追記
- **ランキングが5件未満** → 取得の異常とみなして更新を中止（前回の表示のまま）

## 前週比（▲▼・初登場）
- 集計のたびに「7日前までの28日間」でも同じ集計をして、各商品に `move`（up/down/same/new）と `prev`（前週の順位）を付けます。
- 総合は総合どうし、カテゴリはカテゴリどうしで比べます。前週のTOPに入っていなければ「初登場」です。
- 表示：ランキングページのカード、カテゴリページのランキング枠。トップページのスライダーには出しません。

## GA4 計測
ranking.js が GA4（G-3NLJ7P47CN）に次のイベントを送ります。
- `view_item_list`：ランキングが画面に入ったとき（1回だけ）
- `select_item`：ランキングの商品（またはレビュー）を押したとき

GA4 の「収益化 → eコマース購入」などで、ディメンションを「アイテムリスト名」にすると見られます。
- ランキング｜トップページ
- ランキング｜ランキングページ 総合 ／ パンプス・バレエ など
- ランキング｜カテゴリページ pumps など
