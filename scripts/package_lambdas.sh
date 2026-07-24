#!/usr/bin/env bash
# Package each Lambda into build/<name>.zip: handler + pipeline_shared with
# configs converted YAML->JSON (no third-party deps needed at runtime).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$ROOT/build"
PY="$ROOT/.venv/bin/python"

rm -rf "$BUILD" && mkdir -p "$BUILD"

for name in api_poller ingest profitability; do
  src="$ROOT/lambdas/$name"
  [ -f "$src/handler.py" ] || continue
  stage="$BUILD/$name"
  mkdir -p "$stage"
  cp "$src/handler.py" "$stage/"
  cp -R "$ROOT/shared/pipeline_shared" "$stage/pipeline_shared"
  mkdir -p "$stage/pipeline_shared/config"
  "$PY" - "$ROOT/config" "$stage/pipeline_shared/config" <<'EOF'
import json, pathlib, sys, yaml
src, dst = map(pathlib.Path, sys.argv[1:3])
for f in src.glob("*.yml"):
    (dst / (f.stem + ".json")).write_text(json.dumps(yaml.safe_load(f.read_text())))
EOF
  (cd "$stage" && zip -qr "$BUILD/$name.zip" .)
  echo "built $BUILD/$name.zip"
done
