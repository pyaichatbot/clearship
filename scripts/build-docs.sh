#!/bin/sh
# Build the documentation site into ./site.
# docs/, README.md and .archify/ stay the only sources: this script copies
# them into .docs-build/, rewrites repository-relative links for the site,
# and builds with MkDocs in strict mode. Pass "serve" to preview locally.
set -eu
cd "$(dirname "$0")/.."
repo=https://github.com/pyaichatbot/clearship/blob/main
rm -rf .docs-build
cp -R docs .docs-build
cp -R .archify .docs-build/diagrams
sed -e 's#](docs/#](#g' -e "s#](LICENSE)#]($repo/LICENSE)#g" \
    -e "s#](AGENTS.md)#]($repo/AGENTS.md)#g" -e "s#](examples/#]($repo/examples/#g" README.md > .docs-build/index.md
find .docs-build -name '*.md' -exec sed -i.bak \
    -e 's#](\.\./\.archify/#](diagrams/#g' \
    -e 's#src="\.\./\.archify/#src="../diagrams/#g' \
    -e "s#](\.\./gitlab/#]($repo/gitlab/#g" \
    -e "s#](\.\./templates/#]($repo/templates/#g" \
    -e "s#](\.\./examples/#]($repo/examples/#g" \
    -e "s#](templates/#]($repo/docs/templates/#g" {} +
find .docs-build -name '*.bak' -delete
if [ "${1:-build}" = serve ]; then
  mkdocs serve
else
  mkdocs build --strict
fi
