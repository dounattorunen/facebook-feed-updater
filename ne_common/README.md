# ne_common（ネクストエンジンAPIの共通部品）

ランキング（ranking/）とサイト内検索（search_sales.py）から共通で使う。個人情報は取得しない。

## 受注明細
```python
from ne_common.orders import fetch_order_rows
rows = fetch_order_rows(shop_ids=["10"], start="2026-10-14", end="2026-12-12")
# [{"order_id","row_no","order_date","shop_id","goods_id","model_number","quantity","unit_price","cancelled"}, ...]
# キャンセル・削除は既定で除外（include_cancelled=True で含める）
# extra=["goods_name","subtotal","display_price","selling_price","representation_id","goods_tag"] で項目を追加できる
```

## 商品ページの品番にまとめる
```python
from ne_common.products import site_ids, page_id
ids = site_ids()                      # https://www.bath-ec.com/search/search_index.json の items/oos の id
page_id("474281sale240bl-br", "474281", ids)   # → "474281sale"
```

## ワークフローで使うとき
- リポジトリ直下を PYTHONPATH に入れる（`env: PYTHONPATH: ${{ github.workspace }}`）
- `NE_ACCESS_TOKEN` / `NE_REFRESH_TOKEN` を env で渡す
- **ジョブの最後**に「新しいトークンを Secrets に保存」ステップを置く（ranking.yml の最後のステップをコピー）。
  ネクストエンジンを使うステップは、必ずそれより上に足す
- トークン切れ（NeAuthError）になったら、Mac で `setup_github_tokens.py` を実行し直す
