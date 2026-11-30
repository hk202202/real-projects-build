#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/reports"
export ROOT
python3 - <<'PY'
import json, os, subprocess, sys
from pathlib import Path
root = Path(os.environ["ROOT"])
manifest = json.loads((root / "manifest.json").read_text())
results = []
for p in manifest["projects"]:
    name, kind = p["name"], p.get("kind", "")
    cmd = p.get("build", "skip")
    dest = root / name
    row = {"name": name, "status": "skipped", "log": None}
    if cmd == "skip" or not dest.is_dir():
        results.append(row)
        continue
    log = root / "reports" / f"build-{name}.log"
    try:
        if kind == "python":
            subprocess.run([sys.executable, "-m", "pip", "install", "-e", str(dest), "-q"], check=True, capture_output=True, text=True)
        elif kind == "fullstack":
            subprocess.run(["bash", "-lc", f"cd '{dest}' && npm --prefix frontend ci && npm --prefix frontend run build"], check=True, capture_output=True, text=True)
        row["status"] = "ok"
    except subprocess.CalledProcessError as e:
        row["status"] = "failed"
        log.write_text((e.stdout or "") + "\n" + (e.stderr or ""), encoding="utf-8")
        row["log"] = str(log)
    results.append(row)
(root / "reports" / "last-build.json").write_text(json.dumps({"projects": results}, indent=2))
print(json.dumps({"built": len([r for r in results if r["status"] == "ok"]), "failed": [r["name"] for r in results if r["status"] == "failed"]}))
PY
