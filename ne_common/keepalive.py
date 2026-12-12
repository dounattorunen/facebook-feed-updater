"""APIを1回呼んでトークンを延命する（refresh_token は3日で切れるため、毎日実行）"""
from . import api

api.call("/api_v1_master_shop/search", {"fields": "shop_id", "limit": "1"})
print("OK: トークン有効", "（新しいトークンを受け取りました）" if api.TOKEN_FILE.exists() else "")
