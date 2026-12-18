"""Versioned local artifacts, integrity checks and an atomic release pointer.

Trust boundary: only a trusted training process can write this directory.
Use a single release writer. Readers load one immutable release per process.
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import sklearn

ROOT = Path(os.environ.get("PEAKCAST_HOME", "runs"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(body, f, indent=2, allow_nan=False)
        f.write("\n")
    os.replace(f.name, path)


def state(root=ROOT):
    pointer = root / "release.json"
    return json.loads(pointer.read_text()) if pointer.exists() else {"active": None, "events": []}


def save(model, meta, root=ROOT):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        file = Path(tmp) / "model.joblib"
        joblib.dump(model, file, compress=3)
        meta = dict(meta, sha256=sha(file.read_bytes()), sklearn=sklearn.__version__)
        version = sha(json.dumps(meta, sort_keys=True, allow_nan=False).encode())[:16]
        folder = root / version
        if not folder.exists():
            write_json(Path(tmp) / "manifest.json", meta)
            os.replace(tmp, folder)
    return version


def load(version=None, root=ROOT):
    version = version or state(root)["active"]
    if not version or not re.fullmatch("[0-9a-f]{16}", version):
        raise ValueError("No valid release. Run python -m peakcast.train first.")
    folder = root / version
    meta = json.loads((folder / "manifest.json").read_text())
    file = folder / "model.joblib"
    if (
        sha(json.dumps(meta, sort_keys=True, allow_nan=False).encode())[:16] != version
        or sha(file.read_bytes()) != meta["sha256"]
        or meta["sklearn"] != sklearn.__version__
    ):
        raise ValueError("Artifact integrity or scikit-learn version mismatch")
    return version, joblib.load(file), meta


def switch(action, root=ROOT):
    s = state(root)
    if action == "rollback":
        if len(s["events"]) < 2:
            raise ValueError("No earlier release")
        version = s["events"][-2]["version"]
    elif action in ("promote", "bootstrap"):
        version = json.loads((root / "pending.json").read_text())[
            "candidate" if action == "promote" else "baseline"
        ]
    else:
        raise ValueError("Unknown action")
    _, _, meta = load(version, root)
    if s["active"] == version:
        return version
    if action == "bootstrap" and s["active"]:
        raise ValueError("Cannot overwrite an existing release during bootstrap")
    if action == "promote":
        if not meta["gate"]["approved"]:
            raise ValueError("Challenger did not clear the validation gate")
        _, _, current = load(s["active"], root)
        if current["evaluation_id"] != meta["evaluation_id"]:
            raise ValueError("Replay the incumbent on matching data and folds before promotion")
        if meta["validation_wape"] >= current["validation_wape"]:
            raise ValueError("Active model is at least as accurate on validation")
    s["active"] = version
    s["events"].append(dict(action=action, version=version, utc=datetime.now(timezone.utc).isoformat()))
    write_json(root / "release.json", s)
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["promote", "rollback", "status"])
    args = parser.parse_args()
    if args.action != "status":
        switch(args.action)
    print(json.dumps(state(), indent=2))
