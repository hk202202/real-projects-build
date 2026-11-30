#!/usr/bin/env python3
"""
Token-efficient GitHub REST sync for the Real Projects folder.

Design goals:
- Paginate with Link headers (no fetching full repo trees in agent context).
- Write large responses to disk; stdout stays a compact status JSON.
- Optional GITHUB_TOKEN for higher rate limits (5000/hr vs 60/hr).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API_ROOT = "https://api.github.com"
DEFAULT_MANIFEST = Path(__file__).resolve().parents[1] / "manifest.json"
ROOT = Path(__file__).resolve().parents[1]


def _request(url: str, token: str | None) -> tuple[dict | list | None, dict[str, str]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "real-projects-sync/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            next_url = _link_next(dict(resp.headers))
            data = json.loads(body.decode("utf-8")) if body else None
            return data, {"next": next_url or "", "remaining": resp.headers.get("X-RateLimit-Remaining", "")}
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")[:800]
        raise RuntimeError(f"HTTP {e.code} for {url}: {err}") from e


def _link_next(headers: dict[str, str]) -> str | None:
    link = headers.get("Link") or headers.get("link")
    if not link:
        return None
    for part in link.split(","):
        section = part.strip()
        if 'rel="next"' in section:
            url = section.split(";")[0].strip()
            if url.startswith("<") and url.endswith(">"):
                return url[1:-1]
    return None


def repo_head_sha(owner: str, name: str, token: str | None) -> str:
    url = f"{API_ROOT}/repos/{owner}/{name}/commits?per_page=1"
    data, _ = _request(url, token)
    if not isinstance(data, list) or not data:
        raise RuntimeError(f"No commits for {owner}/{name}")
    return str(data[0]["sha"])


def shallow_clone_or_pull(url: str, dest: Path) -> dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if (dest / ".git").is_dir():
        subprocess.run(
            ["git", "-C", str(dest), "fetch", "--depth", "1", "origin"],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "-C", str(dest), "reset", "--hard", "origin/HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        action = "pulled"
    else:
        subprocess.run(
            ["git", "clone", "--depth", "1", url, str(dest)],
            check=True,
            capture_output=True,
            text=True,
        )
        action = "cloned"
    head = subprocess.check_output(
        ["git", "-C", str(dest), "rev-parse", "HEAD"], text=True
    ).strip()
    return {"action": action, "localHead": head}


def sync_manifest(manifest_path: Path, token: str | None, report_path: Path | None) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    for proj in manifest.get("projects", []):
        repo = proj["repo"]
        owner, name = repo.split("/", 1)
        remote_sha = repo_head_sha(owner, name, token)
        local_dir = ROOT / proj["name"]
        git_result = shallow_clone_or_pull(proj["cloneUrl"], local_dir)
        results.append(
            {
                "name": proj["name"],
                "remoteHead": remote_sha,
                **git_result,
                "inSync": git_result["localHead"].startswith(remote_sha[:7])
                or remote_sha.startswith(git_result["localHead"][:7]),
            }
        )
    summary = {
        "manifest": str(manifest_path),
        "projectCount": len(results),
        "results": results,
    }
    if report_path:
        report_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Real Projects from GitHub (API-light).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "last-sync.json")
    parser.add_argument("--status-only", action="store_true", help="Print rate limit, do not clone.")
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    if args.status_only:
        data, meta = _request(f"{API_ROOT}/rate_limit", token)
        print(json.dumps({"rate_limit": data, "meta": meta}, indent=2))
        return 0

    args.report.parent.mkdir(parents=True, exist_ok=True)
    summary = sync_manifest(args.manifest, token, args.report)
    compact = {
        "projectCount": summary["projectCount"],
        "reportFile": str(args.report),
        "names": [r["name"] for r in summary["results"]],
        "allInSync": all(r["inSync"] for r in summary["results"]),
    }
    print(json.dumps(compact, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        raise SystemExit(1) from exc
