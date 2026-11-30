"""Build and validate Portfolio's portable release. Uses only the Python standard library."""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import zipfile
from pathlib import Path

REPO = "K1taru/Portfolio"
WORKFLOW = ".github/workflows/ci.yml"
WORKFLOW_ID = 330482427
SITE_URL = "https://portfolio.k1taru.space"
SHA = re.compile(r"[0-9a-f]{40}")
MAX_ZIP = 256 * 1024**2
MAX_EXPANDED = 512 * 1024**2
REQUIRED = {"scripts/serve.mjs", "Client/out/index.html", "Client/out/404.html"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(sha, run):
    require(isinstance(sha, str) and SHA.fullmatch(sha), "invalid full commit SHA")
    require(type(run) is int and run > 0, "invalid run ID")
    return dict(repository=REPO, workflow=WORKFLOW, workflow_id=WORKFLOW_ID, sha=sha,
                run_id=run, attempt=1, SITE_URL=SITE_URL, SITE_INDEXABLE="true")


def payload_name(name):
    parts = name.split("/")
    return (name == "scripts/serve.mjs" or name.startswith("Client/out/")) and all(
        part and not part.startswith(".") and part != "node_modules" and
        "\\" not in part and ":" not in part and part.isprintable() for part in parts)


def inventory(root):
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "release contains a symbolic link")
        if path.is_dir() or path == root / "manifest.json":
            continue
        name = path.relative_to(root).as_posix()
        require(path.is_file() and payload_name(name), f"unexpected payload: {name}")
        files[name] = file_hash(path)
    require(REQUIRED <= files.keys(), "incomplete static release")
    return files


def pack(source, output, metadata):
    output.mkdir(parents=True, exist_ok=False)
    (output / "scripts").mkdir()
    shutil.copyfile(source / "scripts/serve.mjs", output / "scripts/serve.mjs",
                    follow_symlinks=False)
    shutil.copytree(source / "Client/out", output / "Client/out", symlinks=True)
    manifest = dict(metadata, files=inventory(output))
    (output / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))


def validate(root, metadata):
    marker = root / "manifest.json"
    require(not marker.is_symlink() and marker.is_file() and marker.stat().st_size <= 4*1024**2,
            "invalid release manifest")
    manifest = json.loads(marker.read_bytes())
    require(manifest == dict(metadata, files=inventory(root)), "release identity or file hash mismatch")
    return manifest


def unpack(archive, dest, metadata):
    dest.mkdir()
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        require(0 < len(members) <= 20000 and sum(m.file_size for m in members) <= MAX_EXPANDED,
                "archive exceeds release limits")
        names = set()
        for member in members:
            name = member.filename.removesuffix("/")
            require(name not in names and member.orig_filename == member.filename, "ambiguous ZIP name")
            names.add(name)
            kind = stat.S_IFMT(member.external_attr >> 16)
            target = dest / name
            if member.is_dir():
                require(kind in (0, stat.S_IFDIR) and (name in {"Client", "Client/out", "scripts"}
                        or payload_name(name)), "unexpected directory")
                target.mkdir(parents=True, exist_ok=True)
                continue
            require(kind in (0, stat.S_IFREG) and (name == "manifest.json" or payload_name(name)),
                    "unexpected archive member")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    return validate(dest, metadata)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["SITE_URL"] == SITE_URL and env["SITE_INDEXABLE"] == "true",
            "unexpected hosted build configuration")
    pack(Path(__file__).resolve().parents[2], args.output, identity(env["GITHUB_SHA"], int(env["GITHUB_RUN_ID"])))
