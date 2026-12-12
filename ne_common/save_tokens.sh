#!/bin/bash
# ジョブ中に API が新しいトークンを返していたら、GitHub Secrets に書き戻す（ワークフローの最後のステップで実行）
set -e
F="${NE_TOKEN_FILE:-ne_tokens_out.json}"
if [ -f "$F" ]; then
  A=$(jq -r .access_token "$F"); R=$(jq -r .refresh_token "$F")
  echo "::add-mask::$A"; echo "::add-mask::$R"
  printf '%s' "$A" | gh secret set NE_ACCESS_TOKEN --repo "$GITHUB_REPOSITORY"
  printf '%s' "$R" | gh secret set NE_REFRESH_TOKEN --repo "$GITHUB_REPOSITORY"
  rm -f "$F"
  echo "トークンを更新しました"
else
  echo "トークンの変更なし"
fi
