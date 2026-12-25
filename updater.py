#!/usr/bin/env python3
"""
updater.py — apply an update package (patch zip) to this project.

An update zip contains ONLY the files that changed, plus a manifest:

    update.json
    {
      "version": "1.3.0",
      "date": "2026-12-21",
      "title": "…",
      "notes": ["…", "…"],
      "files": [ {"path": "server.py", "op": "replace"},
                 {"path": "static/app.js", "op": "replace"},
                 {"path": "old_module.py", "op": "delete"} ],
      "new_files": ["static/fonts/Vazirmatn-Regular.woff2"]
    }

Usage:
    python updater.py update  ../iran-lpr-v1.3.0.zip      # back up + replace files
    python updater.py rollback                            # undo the last update
    python updater.py info                                # installed version + history

Every update is backed up to backups/v<old>-to-v<new>/ so a rollback is one command.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "version.json"
BACKUP_DIR = ROOT / "backups"
SKIP_PARTS = {"data", "backups", ".venv", "__pycache__", ".git", "runs"}


# --------------------------------------------------------------------------- #
def load_version() -> dict:
    if VERSION_FILE.exists():
        try:
            return json.loads(VERSION_FILE.read_text("utf-8"))
        except Exception:
            pass
    return {"version": "0.0.0", "history": []}


def save_version(v: dict) -> None:
    VERSION_FILE.write_text(json.dumps(v, ensure_ascii=False, indent=2), "utf-8")


def _safe_target(rel: str) -> Path:
    """Reject absolute paths and '..' — an update must never write outside the project.

    Containment is checked with ``Path.relative_to`` instead of a string prefix:
    stringifying a Windows path yields ``C:\\...`` (backslash separators), so the
    old ``startswith(str(ROOT) + "/")`` check rejected *every* legitimate update
    on Windows. ``relative_to`` is separator-agnostic and also works on
    Python 3.8 (unlike ``Path.is_relative_to``, which is 3.9+).
    """
    root = ROOT.resolve()
    p = (root / rel).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        raise ValueError(f"unsafe path in update: {rel}") from None
    # the parts of a zip/manifest path always use forward slashes; normalise
    # backslashes too so a Windows-style "data\\x" cannot slip past SKIP_PARTS.
    if any(part in SKIP_PARTS for part in Path(str(rel).replace("\\", "/")).parts):
        raise ValueError(f"refusing to touch protected path: {rel}")
    return p


_MAX_ENTRY_BYTES = 512 * 1024 * 1024     # هیچ فایل پکیج از این بزرگ‌تر نیست (مدل‌ها ≪ این‌اند)


def _atomic_extract(zf: zipfile.ZipFile, src: str, target: Path) -> None:
    """v1.15.2: اول فایل موقت در همان پوشه، بعد جایگزینی اتمیک — قطع برق وسط کپی، فایل را بریده رها نمی‌کند."""
    tmp = target.parent / (target.name + ".tmp-partial")
    try:
        with zf.open(src) as fp, open(tmp, "wb") as out:
            shutil.copyfileobj(fp, out)
        tmp.replace(target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _atomic_copy(saved: Path, target: Path) -> None:
    tmp = target.parent / (target.name + ".tmp-partial")
    try:
        shutil.copy2(saved, tmp)
        tmp.replace(target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _find_manifest(zf: zipfile.ZipFile) -> tuple[str, dict]:
    names = zf.namelist()
    for cand in ("update.json", "manifest.json"):
        for n in names:
            if n == cand or n.endswith("/" + cand):
                return n.rsplit(cand, 1)[0].rstrip("/") if "/" in n else "", json.loads(zf.read(n).decode("utf-8"))
    raise SystemExit("update.json not found — this is not an update package")


# --------------------------------------------------------------------------- #
def cmd_info() -> int:
    v = load_version()
    print(f"installed version : {v.get('version')}")
    print(f"released          : {v.get('date', '—')}")
    hist = v.get("history") or []
    if hist:
        print("\nhistory:")
        for h in hist:
            print(f"  v{h.get('version'):<8} {h.get('date', '')}  {h.get('title', '')}")
    return 0


def cmd_update(zip_path: str) -> int:
    zpath = Path(zip_path).expanduser().resolve()
    if not zpath.exists() and not zpath.is_absolute():
        zpath = (ROOT.parent / zip_path).resolve()
    if not zpath.exists():
        print(f"file not found: {zip_path}")
        return 1

    cur = load_version()
    cur_ver = cur.get("version", "0.0.0")
    with zipfile.ZipFile(zpath) as zf:
        prefix, man = _find_manifest(zf)
        new_ver = man.get("version", "next")
        print(f"package : {man.get('title', '—')}")
        print(f"version : {cur_ver}  ->  {new_ver}")
        if man.get("notes"):
            print("changes :")
            for n in man["notes"]:
                print("   •", n)

        if new_ver == cur_ver:
            print("\nsame version — nothing to do (use --force to apply anyway)")
            if "--force" not in sys.argv:
                return 0

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = BACKUP_DIR / f"v{cur_ver}-to-v{new_ver}-{stamp}"
        backup.mkdir(parents=True, exist_ok=True)

        # 1) resolve + validate every file first (fail before touching anything)
        plan: list[tuple[str, str, Path]] = []
        for f in man.get("files", []):
            rel = f["path"]
            op = f.get("op", "replace")
            plan.append((rel, op, _safe_target(rel)))
        for rel in man.get("new_files", []):
            if all(rel != r for r, _, _ in plan):
                plan.append((rel, "add", _safe_target(rel)))
        for rel in man.get("deleted", []):
            plan.append((rel, "delete", _safe_target(rel)))

        # 2) apply
        applied, backed = [], 0
        for rel, op, target in plan:
            src = f"{prefix + '/' if prefix else ''}{rel}"
            if op == "delete":
                if target.exists():
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup / rel)
                    target.unlink()
                    backed += 1
                applied.append(f"delete  {rel}")
                continue
            if src not in zf.namelist():
                print(f"  ! missing in zip: {src}")
                continue
            if zf.getinfo(src).file_size > _MAX_ENTRY_BYTES:
                print(f"  ! entry too large, skipped: {src}")
                continue
            if target.exists():
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup / rel)
                backed += 1
            target.parent.mkdir(parents=True, exist_ok=True)
            _atomic_extract(zf, src, target)
            applied.append(f"{'add    ' if op == 'add' else 'replace'} {rel}")

        # 3) remember what we did (so rollback knows)
        meta = {
            "from": cur_ver, "to": new_ver, "date": man.get("date", ""),
            "title": man.get("title", ""), "applied_at": stamp,
            "files": [{"path": r, "op": o} for r, o, _ in plan],
        }
        (backup / "_backup.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")

        cur["version"] = new_ver
        cur["date"] = man.get("date", cur.get("date", ""))
        hist = [h for h in (cur.get("history") or []) if h.get("version") != new_ver]
        hist.append({
            "version": new_ver, "date": man.get("date", ""),
            "title": man.get("title", ""), "notes": man.get("notes", []),
            "applied_at": stamp, "installed_from": cur_ver,
        })
        def _vkey(h):
            # numeric version sort: plain string sort would order 1.10.0 before 1.9.3
            return [int(x) if x.isdigit() else 0 for x in str(h.get("version", "")).split(".")]
        cur["history"] = sorted(hist, key=_vkey)
        save_version(cur)

        print(f"\napplied {len(applied)} file(s), {backed} backed up")
        for a in applied:
            print("   ", a)
        print(f"\nbackup: {backup}")
        print("next: restart the server (run.bat / ./run.sh).")
        print("undo: python updater.py rollback")
    return 0


def cmd_rollback() -> int:
    backs = sorted([d for d in BACKUP_DIR.glob("v*-to-v*") if (d / "_backup.json").exists()],
                   key=lambda d: d.stat().st_mtime) if BACKUP_DIR.exists() else []
    if not backs:
        print("no backups to roll back to")
        return 1
    last = backs[-1]
    meta = json.loads((last / "_backup.json").read_text("utf-8"))
    restored = 0
    for f in meta.get("files", []):
        rel, op = f["path"], f.get("op")
        saved = last / rel
        target = _safe_target(rel)
        if saved.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            _atomic_copy(saved, target)
            restored += 1
        elif op == "add" and target.exists():
            target.unlink()          # file did not exist before the update
    cur = load_version()
    cur["version"] = meta.get("from", cur.get("version"))
    cur["history"] = [h for h in (cur.get("history") or []) if h.get("version") != meta.get("to")]
    save_version(cur)
    shutil.rmtree(last, ignore_errors=True)
    print(f"rolled back v{meta.get('to')} -> v{meta.get('from')}  ({restored} file(s) restored)")
    print("restart the server to load the old code.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="apply an update package to this project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("update"); up.add_argument("zip"); up.add_argument("--force", action="store_true")
    sub.add_parser("rollback")
    sub.add_parser("info")
    a = ap.parse_args()
    if a.cmd == "update":
        return cmd_update(a.zip)
    if a.cmd == "rollback":
        return cmd_rollback()
    return cmd_info()


if __name__ == "__main__":
    raise SystemExit(main())
