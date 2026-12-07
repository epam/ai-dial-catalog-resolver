#!/usr/bin/env bash
set -euo pipefail

git config --global user.name "$GIT_USER_NAME"
git config --global user.email "$GIT_USER_EMAIL"

# GitHub access: gh reads GH_TOKEN from ~/devcontainer.env; the credential helper
# lets git push over HTTPS with it.
if [ -n "${GH_TOKEN:-}" ]; then
  gh auth setup-git
else
  echo "GH_TOKEN is not set; add it to ~/devcontainer.env on the host to push to GitHub and read CI status."
fi
git remote get-url github >/dev/null 2>&1 \
  || git remote add github https://github.com/epam/ai-dial-catalog-resolver.git
# The image has no ssh client, so an SSH `origin` makes `git pull` (and VS Code's Pull) fail.
# Point it at HTTPS, which the credential helper above covers.
if git remote get-url origin 2>/dev/null | grep -q '^git@github.com:'; then
  git remote set-url origin https://github.com/epam/ai-dial-catalog-resolver.git
fi

poetry install --no-root

# Local DIAL Core (compose service `core`): demo key and URL for Terraform runs.
[ -e dial-core/.env ] || cp dial-core/.env.example dial-core/.env

# The published epam/aidial provider is installed by `terraform init`; just cache plugins
# in the persistent home volume so re-inits are fast.
mkdir -p "$HOME/.terraform.d/plugin-cache"
if [ ! -e "$HOME/.terraformrc" ]; then
  echo "plugin_cache_dir = \"$HOME/.terraform.d/plugin-cache\"" > "$HOME/.terraformrc"
fi
