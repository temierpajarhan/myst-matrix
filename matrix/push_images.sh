#!/usr/bin/env bash
# Build and push multi-arch images (linux/amd64 + linux/arm64) for Oracle Ampere
# (arm64) and Akash/VPS (amd64) through docker buildx.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -z "${REGISTRY:-}" ]; then
  if [ -n "${GITHUB_REPOSITORY_OWNER:-}" ]; then
    REGISTRY="ghcr.io/${GITHUB_REPOSITORY_OWNER}"
  else
    origin_url="$(git -C "$SCRIPT_DIR" remote get-url origin 2>/dev/null || true)"
    owner="$(printf '%s' "$origin_url" | sed -nE 's#(git@|https://)github\.com[:/]([^/]+)/.*#\2#p')"
    if [ -z "$owner" ]; then
      echo "REGISTRY is not set and GitHub owner could not be detected from git remote" >&2
      exit 1
    fi
    REGISTRY="ghcr.io/${owner}"
  fi
fi

TAG="${TAG:-1.43.8-matrix}"
PLATFORMS="${PLATFORMS:-linux/amd64,linux/arm64}"

if ! docker buildx inspect matrix-builder >/dev/null 2>&1; then
  docker buildx create --name matrix-builder --use
else
  docker buildx use matrix-builder
fi
docker buildx inspect --bootstrap >/dev/null

echo "Building and pushing ${REGISTRY}/myst-mutator:${TAG} (${PLATFORMS})"
docker buildx build \
  --platform "$PLATFORMS" \
  --push \
  -t "${REGISTRY}/myst-mutator:${TAG}" \
  -t "${REGISTRY}/myst-mutator:latest" \
  -f "$SCRIPT_DIR/Dockerfile" \
  "$SCRIPT_DIR"

echo "Building and pushing ${REGISTRY}/myst-sdk-client:${TAG} (${PLATFORMS})"
docker buildx build \
  --platform "$PLATFORMS" \
  --push \
  -t "${REGISTRY}/myst-sdk-client:${TAG}" \
  -t "${REGISTRY}/myst-sdk-client:latest" \
  -f "$SCRIPT_DIR/Dockerfile.sdk" \
  "$SCRIPT_DIR"

echo "Done:"
echo "  full node:  ${REGISTRY}/myst-mutator:${TAG}"
echo "  sdk client: ${REGISTRY}/myst-sdk-client:${TAG}"
