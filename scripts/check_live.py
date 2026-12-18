"""Check that the publicly served files match the verified release without running remote code."""

import hashlib
import json
import os
from urllib.request import urlopen

SITE = os.getenv("PAGE", "https://ramsairohit.github.io/Datascience4/").rstrip("/") + "/"
FILES = {"index.html", "app.mjs", "predict.mjs", "site.css", "replay.html", "model.json"}
REVISION = os.getenv("GITHUB_SHA", "")[:12]


def fetch(name):
    with urlopen(SITE + name + "?revision=" + REVISION, timeout=12) as response:
        return response.read(3_000_000)


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


def check():
    raw = fetch("release.json")
    if expected := os.getenv("EXPECTED_DIGEST"):
        if digest(raw) != expected:
            raise ValueError("Published manifest differs from the artifact tested by CI")
    manifest = json.loads(raw)
    if REVISION and manifest["revision"] != REVISION:
        raise ValueError("Waiting for the correct Git revision")
    if set(manifest["sha256"]) != FILES:
        raise ValueError("Unexpected public asset list")
    for name in sorted(FILES):
        contents = fetch(name)
        if digest(contents) != manifest["sha256"][name]:
            raise ValueError(f"Digest mismatch for {name}")
        if name == "model.json":
            model = json.loads(contents)
            if model["version"] != manifest["version"] or model["revision"] != manifest["revision"]:
                raise ValueError("Published model mismatch")
        print("Verified", name, len(contents), "bytes")
    print("Live model", manifest["version"], "Git revision", manifest["revision"])


if __name__ == "__main__":
    check()
