#!/usr/bin/env bash
# One-command GitHub + CI + zero-flight bootstrap.
#
# Run once after `gh auth login -h github.com`:
#   ./matrix/auto_deploy_all.sh
#
# What it does:
#   1. Loads ~/.env (STATE_KEY, GEMINI_API_KEY, AKASH_API_KEY, MYST_SDK_TOKEN).
#   2. Commits safe files to `main` and creates a private GitHub repo if needed.
#   3. Pushes `main` and uploads GitHub Actions secrets from ~/.env.
#   4. Waits for the matrix-ci workflow to finish green.
#   5. Makes the ghcr.io packages public (Akash providers pull without creds).
#   6. Starts `python3 matrix/orchestrator.py --zero-flight` if all keys exist;
#      otherwise prints the exact missing values.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

log() { printf '[auto-deploy] %s\n' "$*" >&2; }
die() { printf '[auto-deploy] ERROR: %s\n' "$*" >&2; exit 1; }

# ---------- 1. load ~/.env without overriding already exported values ----------
if [ -f "$HOME/.env" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
    esac
    case "$line" in
      *=*)
        name="${line%%=*}"
        value="${line#*=}"
        name="$(printf '%s' "$name" | sed -e 's/^export[[:space:]]*//' -e 's/[[:space:]]*$//')"
        value="${value%\"}"; value="${value#\"}"
        value="${value%\'}"; value="${value#\'}"
        case "$name" in
          ''|*[!A-Za-z0-9_]*) continue ;;
        esac
        if [ -z "${!name:-}" ]; then
          export "$name=$value"
        fi
        ;;
    esac
  done < "$HOME/.env"
fi

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"
}
require_cmd git
require_cmd gh
require_cmd python3

# ---------- 2. GitHub auth ----------
if ! gh auth status >/dev/null 2>&1; then
  die "gh is not authorized. Run: gh auth login -h github.com  (then rerun $0)"
fi
OWNER="$(gh api user -q .login)"
[ -n "$OWNER" ] || die "could not resolve GitHub login"
export GITHUB_REPOSITORY_OWNER="$OWNER"
log "GitHub owner: $OWNER"

REPO_NAME="${REPO_NAME:-myst-matrix}"
BRANCH="main"
REPO_SSH="${REPO_SSH:-git@github.com:$OWNER/$REPO_NAME.git}"
REPO_HTTPS="https://github.com/$OWNER/$REPO_NAME.git"

# ---------- 3. git repo + clean commit ----------
if [ ! -d .git ]; then
  git init -b "$BRANCH"
fi
git symbolic-ref -q HEAD >/dev/null || git checkout -b "$BRANCH"
if [ -z "$(git config user.email || true)" ]; then
  git config user.email "$OWNER@users.noreply.github.com"
  git config user.name "$OWNER"
fi
SAFE_PATHS=(.gitignore matrix .github tests .env.example)
for p in "${SAFE_PATHS[@]}"; do
  [ -e "$p" ] && git add "$p"
done
if git diff --cached --quiet; then
  log "no new changes to commit"
else
  git commit -m "Update matrix zero-flight deployment bundle

Co-Authored-By: Freebuff <noreply@freebuff.com>"
fi
# Guard: secrets must never be staged.
if git ls-files --cached | grep -Eq '(^|/)(\.env$|seed\.txt$|.*\.age$|.*\.tfstate|.*password.*)'; then
  die "refusing to push: a secret-looking file is staged (git ls-files --cached)"
fi

# ---------- 4. remote + push ----------
# Prefer SSH when the key already works: git@github.com:$OWNER/$REPO_NAME.git
REMOTE_URL="${REMOTE_URL:-}"
if [ -z "$REMOTE_URL" ]; then
  if [ "${USE_SSH_REMOTE:-1}" = "1" ] \
      && ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new git@github.com 2>&1 \
        | grep -q "successfully authenticated"; then
    REMOTE_URL="$REPO_SSH"
  else
    REMOTE_URL="$REPO_HTTPS"
  fi
fi
log "remote: $REMOTE_URL"

if ! git remote get-url origin >/dev/null 2>&1; then
  if gh repo view "$OWNER/$REPO_NAME" >/dev/null 2>&1; then
    git remote add origin "$REMOTE_URL"
  else
    log "creating private repo $OWNER/$REPO_NAME"
    gh repo create "$OWNER/$REPO_NAME" --private --source . --remote origin \
      || die "could not create $OWNER/$REPO_NAME; create an empty private repo, then rerun"
  fi
fi
git push -u origin "$BRANCH"

# ---------- 5. GitHub Actions secrets (values never printed) ----------
set_secret() {
  local name="$1" value="${2:-}"
  if [ -n "$value" ]; then
    printf '%s' "$value" | gh secret set "$name" >/dev/null
    log "secret set: $name"
  else
    log "secret skipped (empty): $name"
  fi
}
[ -n "${STATE_KEY:-}" ] || die "STATE_KEY is missing in ~/.env"
set_secret STATE_KEY "${STATE_KEY:-}"
set_secret GEMINI_API_KEY "${GEMINI_API_KEY:-}"
set_secret CLOUDFLARE_API_TOKEN "${CLOUDFLARE_API_TOKEN:-}"
set_secret CLOUDFLARE_ACCOUNT_ID "${CLOUDFLARE_ACCOUNT_ID:-}"
set_secret MYST_SDK_TOKEN "${MYST_SDK_TOKEN:-}"
set_secret AKASH_API_KEY "${AKASH_API_KEY:-}"

# ---------- 6. wait for matrix-ci ----------
# layer1-ci runs only when matrix/layer1 changed; report it when present.
for _wf in matrix-ci meta-actor-ci reagents-ci layer1-ci; do
  log "workflow $_wf: $(gh run list --workflow=$_wf.yml --branch "$BRANCH" --limit 1 \
        --json status,conclusion -q '.[0] | "\(.status)/\(.conclusion)"' 2>/dev/null || echo 'no runs yet')"
done

log "waiting for matrix-ci workflow on $BRANCH"
sleep 5
RUN_ID=""
for _ in $(seq 1 30); do
  RUN_ID="$(gh run list --workflow=matrix-ci.yml --branch "$BRANCH" --limit 1 \
            --json databaseId,headSha -q '.[0].databaseId' 2>/dev/null || true)"
  [ -n "$RUN_ID" ] && [ "$RUN_ID" != "null" ] && break
  sleep 5
done
if [ -n "$RUN_ID" ] && [ "$RUN_ID" != "null" ]; then
  if ! gh run watch "$RUN_ID" --exit-status; then
    log "matrix-ci run $RUN_ID failed; inspect: gh run view $RUN_ID --log-failed"
    exit 1
  fi
  log "matrix-ci run $RUN_ID is green"
else
  log "WARNING: no matrix-ci run found yet; check: gh run list --workflow=matrix-ci.yml"
fi

# ---------- 7. make ghcr packages public (best effort) ----------
for pkg in myst-mutator myst-sdk-client; do
  if gh api --method PATCH "/user/packages/container/$pkg" -f visibility=public >/dev/null 2>&1; then
    log "ghcr package public: $pkg"
  else
    log "could not switch ghcr package $pkg to public automatically."
    log "  Set it manually: https://github.com/users/$OWNER/packages/container/$pkg/settings (Change visibility -> Public)"
    log "  Or with a token that has packages:write + admin:org scope: gh api --method PATCH /users/$OWNER/packages/container/$pkg -f visibility=public"
  fi
done

# ---------- 8. live zero-flight launch ----------
MISSING=()
[ -n "${STATE_KEY:-}" ] || MISSING+=("STATE_KEY")
[ -n "${AKASH_API_KEY:-}" ] || MISSING+=("AKASH_API_KEY")
[ -n "${MYST_SDK_TOKEN:-}" ] || MISSING+=("MYST_SDK_TOKEN")
export SDK_IMAGE="${SDK_IMAGE:-ghcr.io/$OWNER/myst-sdk-client:${IMAGE_TAG:-1.43.8-matrix}}"
export IMAGE="${IMAGE:-ghcr.io/$OWNER/myst-mutator:${IMAGE_TAG:-1.43.8-matrix}}"
export GITHUB_REPOSITORY_OWNER="$OWNER"

if [ "${#MISSING[@]}" -gt 0 ]; then
  log "missing values in ~/.env: ${MISSING[*]}"
  log "add them, then run: python3 matrix/orchestrator.py --zero-flight"
  python3 matrix/orchestrator.py --zero-flight --dry-run
  exit 0
fi

log "starting zero-flight orchestrator (image: $SDK_IMAGE)"
exec python3 matrix/orchestrator.py --zero-flight \
  --targets "akash-console:${AKASH_TARGET_NAME:-zero}"
