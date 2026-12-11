"""毎日1回APIを呼んでトークンを延命する（refresh_token は3日で切れるため）"""
import ne_api

js = ne_api.call("/api_v1_master_shop/search", {"fields": "shop_id", "limit": "1"})
print("OK: トークン有効", "（更新あり）" if __import__("os").path.exists(ne_api.OUT) else "")
