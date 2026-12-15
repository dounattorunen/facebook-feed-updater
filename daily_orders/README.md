# 受注一覧CSVの自動送信

毎朝、前日の受注一覧CSVを作ってメールで送る（権藤さんの売上集計 uriage_shukei.bat 用）。

- 中身：ネクストエンジンの受注伝票画面のCSVと同じ28列・Shift-JIS。受注日が前日・受注キャンセル区分=0・全店舗
- 個人情報の列（ピッキング指示内容・購入者名・送り先名・送り先〒・送り先住所・発送伝票番号・備考）は空欄。API でも取得しない
- 2026/12/14 分で、画面から出力したCSVと個人情報以外の全列が一致することを確認済み（受注番号は画面CSVがExcelで崩れていたため除く）
- このリポジトリは公開なので、CSV・金額・件数はリポジトリにもログにも残さない。`sent_days.txt` には送った日付だけを記録
- 送り直し：Actions の「受注一覧CSVの自動送信」→ Run workflow で日付を入れる

Secrets：SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWORD / MAIL_FROM / MAIL_TO
