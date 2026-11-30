"""Pull a verified hosted Portfolio release. Install alongside github.py and release.py."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import http.client
import json
import os
import pwd
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

from github import GitHub
from release import MAX_EXPANDED, MAX_ZIP, SHA, SITE_URL, file_hash, identity, require, unpack, validate

ROOT = Path.home() / "srv/source/Portfolio/.deploy"


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, data):
    temp = path.with_suffix(".tmp")
    with temp.open("w") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    sync_dir(path.parent)


def read(path):
    return json.loads(path.read_bytes()) if path.exists() else None


@contextmanager
def locked(root):
    with (root / "pull.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def private_file(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
            stat.S_IMODE(info.st_mode) == 0o600, f"expected owner-only 0600 file: {path}")
    return path.read_text()


def port_from(config, staging):
    settings = {}
    for line in config.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key in {"PORT", "SITE_URL", "SITE_INDEXABLE"}:
            require(key not in settings, f"duplicate {key}")
            settings[key] = value.strip().strip("\"'")
    port = int(settings["PORT"])
    require(settings.get("SITE_URL") == SITE_URL and settings.get("SITE_INDEXABLE") == "true",
            "app configuration differs from the hosted production build")
    require(0 < port < 65536 and (port != 3009 if staging else port == 3009), "unexpected origin port")
    return port


class Service:
    def __init__(self, unit, port, scope="--user"):
        self.unit, self.port, self.scope = unit, port, scope

    def restart(self):
        subprocess.run(["systemctl", self.scope, "restart", self.unit], check=True, timeout=45)

    def healthy(self, release, expected):
        for _ in range(8):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
            try:
                pid = subprocess.check_output(["systemctl", self.scope, "show", "-p", "MainPID",
                                               "--value", self.unit], text=True, timeout=3).strip()
                sockets = subprocess.check_output(["ss", "-H", "-ltnp", f"sport = :{self.port}"],
                                                  text=True, timeout=3)
                local = f"127.0.0.1:{self.port}"
                if (pid.isdigit() and int(pid) > 0 and Path(f"/proc/{pid}/cwd").resolve() == release
                        and any(local in row.split() and f"pid={pid}," in row for row in sockets.splitlines())):
                    conn.request("GET", "/")
                    response = conn.getresponse()
                    if (response.status == 200 and response.getheader("Content-Type", "").startswith("text/html")
                            and hashlib.sha256(response.read(16 * 1024**2 + 1)).hexdigest() == expected):
                        return True
            except (OSError, http.client.HTTPException, subprocess.SubprocessError):
                pass
            finally:
                conn.close()
            time.sleep(0.5)
        return False


class Pull:
    def __init__(self, root, git, service, staging):
        self.root, self.git, self.service, self.staging = root, git, service, staging
        self.pending = root / "pending.json"
        self.good = root / "last-good.json"
        self.current = root / "current"

    def release(self, sha):
        require(isinstance(sha, str) and SHA.fullmatch(sha), "invalid local release SHA")
        return self.root / "releases" / sha

    def event(self, txn, outcome, stage):
        data = dict(time=datetime.now(timezone.utc).isoformat(), sha=txn["sha"],
                    run=str(txn["run"]), outcome=outcome, stage=stage)
        print(json.dumps(data), flush=True)
        with (self.root / "logs/deploy.jsonl").open("a") as stream:
            stream.write(json.dumps(data) + "\n")

    def healthy(self, sha):
        if not sha or not self.current.is_symlink() or self.current.resolve() != self.release(sha):
            return False
        release = self.release(sha)
        try:
            marker = release / "manifest.json"
            receipt = read(self.root / "receipts" / f"{sha}.json")
            if not receipt or file_hash(marker) != receipt["manifest"]:
                return False
            expected = read(marker)["files"]["Client/out/index.html"]
            return self.service.healthy(release, expected)
        except (OSError, KeyError, ValueError):
            return False

    def install(self, candidate, dry=False):
        sha = candidate["sha"]
        dest = self.release(sha)
        metadata = identity(sha, candidate["run"])
        receipt = self.root / "receipts" / f"{sha}.json"
        if not dry and dest.exists():
            saved = read(receipt)
            require(saved and saved["build"] == candidate and
                    saved["manifest"] == file_hash(dest / "manifest.json"), "cached release identity changed")
            validate(dest, metadata)
            return
        require(shutil.disk_usage(self.root).free > MAX_ZIP + MAX_EXPANDED, "insufficient staging space")
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            archive, extracted = Path(temporary) / "artifact.zip", Path(temporary) / "release"
            self.git.download(candidate, archive)
            unpack(archive, extracted, metadata)
            if not dry:
                # Persist the extracted tree before publishing a receipt/pointer that can survive reboot.
                for directory, _, names in os.walk(extracted, topdown=False):
                    for name in names:
                        with (Path(directory) / name).open("rb") as stream:
                            os.fsync(stream.fileno())
                    sync_dir(directory)
                save(receipt, dict(build=candidate, manifest=file_hash(extracted / "manifest.json")))
                extracted.rename(dest)
                sync_dir(dest.parent)

    def switch(self, sha):
        link = self.root / "current.next"
        link.unlink(missing_ok=True)
        link.symlink_to(self.release(sha))
        link.replace(self.current)
        sync_dir(self.root)
        self.service.restart()

    def status(self, txn, state):
        if not self.staging:
            if not txn.get("deployment"):
                txn["deployment"] = self.git.deployment(txn)
                save(self.pending, txn)
            self.git.status(txn["deployment"], state)

    def finish(self, txn, state):
        txn.update(phase="final", result=state)
        save(self.pending, txn)
        self.event(txn, state, txn["mode"])
        self.reconcile_final(txn)

    def reconcile_final(self, txn):
        expected = txn["sha"] if txn["result"] == "success" else txn["previous"]
        if expected and not self.healthy(expected):
            self.status(txn, "error")
            raise ValueError("recorded release is no longer healthy; inspect pending state")
        self.status(txn, txn["result"])
        self.pending.unlink()
        sync_dir(self.root)

    def accept(self, txn):
        save(self.good, dict(sha=txn["sha"], previous=txn["previous"], run=txn["run"],
                             operation=txn["operation"], deployment=txn.get("deployment")))
        if txn["mode"] == "rollback":
            save(self.root / "held.json", {"sha": txn["previous"]})
        self.finish(txn, "success")

    def restore(self, txn):
        previous = txn["previous"]
        # Remain in recovery across a second crash, even if the candidate later responds.
        txn["phase"] = "restoring"
        save(self.pending, txn)
        try:
            require(previous, "first handoff failed; restore the legacy system service at the console")
            if not self.healthy(previous):
                self.verify_local(previous)
                self.switch(previous)
                require(self.healthy(previous), "rollback readiness failed")
        except (OSError, ValueError, subprocess.SubprocessError):
            txn["phase"] = "blocked"
            save(self.pending, txn)
            self.event(txn, "error", "rollback")
            self.status(txn, "error")
            raise
        save(self.good, txn["baseline"])
        save(self.root / "held.json", {"sha": txn["sha"]})
        self.finish(txn, "failure")
        raise ValueError("activation failed; previous healthy release restored")

    def verify_local(self, sha):
        record = read(self.root / "receipts" / f"{sha}.json")
        require(record and record["build"]["sha"] == sha, "missing verified local release")
        self.install(record["build"])
        return record["build"]

    def apply(self, txn):
        # 'gate' is durable before any GitHub write. A lost POST response can be recovered by operation ID.
        self.status(txn, "in_progress")
        if txn["mode"] == "apply" and self.git.head() != txn["sha"]:
            self.finish(txn, "error")
            raise ValueError("main advanced before activation")
        txn["phase"] = "switching"
        save(self.pending, txn)
        try:
            self.switch(txn["sha"])
            require(self.healthy(txn["sha"]), "candidate readiness failed")
        except (OSError, ValueError, subprocess.SubprocessError):
            self.restore(txn)
        self.accept(txn)

    def recover(self, txn, mode):
        phase = txn["phase"]
        if phase == "final":
            if mode == "rollback" and txn["result"] == "success" and not self.healthy(txn["sha"]):
                self.restore(txn)
            self.reconcile_final(txn)
        elif phase == "gate":
            # Never resume an old approval. Close this attempt while the baseline is still serving.
            self.finish(txn, "error")
        elif phase == "switching" and self.healthy(txn["sha"]):
            self.accept(txn)
        elif phase == "blocked" and mode != "rollback":
            self.status(txn, "error")
            raise ValueError("rollback needs console recovery; automatic promotion paused")
        else:
            self.restore(txn)

    def confirm_legacy(self, txn, good):
        require(not self.staging, "legacy recovery is production-only")
        if txn is None:
            require(good and good.get("previous") is None, "no first handoff to recover")
            txn = dict(good, mode="apply")
        require(txn.get("previous") is None, "use rollback for later releases")
        legacy = Path.home() / "srv/IAM-K1taru"
        digest = private_file(self.root / "config/legacy-homepage.sha256").strip()
        require(Service("iam-k1taru.service", 3009, "--system").healthy(legacy, digest),
                "the saved homepage must be served by the legacy system unit")
        txn["phase"] = "legacy-restored"
        save(self.pending, txn)
        self.status(txn, "failure")
        save(self.root / "held.json", {"sha": txn["sha"]})
        self.good.unlink(missing_ok=True)
        self.current.unlink(missing_ok=True)
        self.event(txn, "failure", "legacy-rollback")
        self.pending.unlink()
        sync_dir(self.root)

    def run(self, mode, expected_sha=None):
        good = read(self.good)
        previous = good["sha"] if good else None
        if mode == "ready":
            require(previous == expected_sha and self.healthy(previous), "expected known-good site is not serving")
            print(f"Known-good release {previous} owns the listener and serves the verified homepage")
            return
        txn = read(self.pending)
        if mode == "confirm-legacy" or (txn and txn["phase"] == "legacy-restored" and mode in {"apply", "rollback"}):
            self.confirm_legacy(txn, good)
            return
        if txn and mode in {"apply", "rollback"}:
            self.recover(txn, mode)
            print("Reconciled pending operation. Check the observed release before another request.")
            return
        require(not txn, "pending operation requires reconciliation")
        if previous and mode != "rollback":
            require(self.healthy(previous), "known-good release is unhealthy")
        if mode == "rollback":
            require(good and good.get("previous"), "no earlier verified release")
            candidate = self.verify_local(good["previous"])
        else:
            sha = self.git.head()
            require(expected_sha is None or sha == expected_sha, "current main differs from rehearsed SHA")
            if mode == "apply" and (sha == previous or read(self.root / "held.json") == {"sha": sha}):
                print(f"No activation for already installed or held main {sha}")
                return
            candidate = self.git.candidate(sha)
            if candidate is None:
                print(f"No eligible first owner run for {sha}")
                require(mode == "apply" and previous, "eligible release required")
                return
            print(json.dumps(candidate), flush=True)
            if mode == "inspect":
                return
            self.install(candidate, dry=mode == "dry-run")
            require(self.git.head() == sha, "main advanced while preparing release")
            if mode in {"prepare", "dry-run"}:
                return
        if not good:
            require(not self.current.is_symlink() and not self.current.exists(), "unexplained current release")
        txn = dict(candidate, previous=previous, baseline=good, mode=mode, phase="gate",
                   operation=uuid.uuid4().hex)
        save(self.pending, txn)
        self.apply(txn)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inspect", "dry-run", "prepare", "apply", "rollback", "confirm-legacy", "ready"))
    parser.add_argument("--staging", action="store_true")
    parser.add_argument("--expect-sha", help="require this exact commit for apply or ready")
    args = parser.parse_args()
    if args.expect_sha is not None and (args.mode not in {"apply", "ready"} or not SHA.fullmatch(args.expect_sha)):
        parser.error("--expect-sha requires apply or ready and a full lowercase SHA")
    if args.mode == "ready" and not args.expect_sha:
        parser.error("ready requires --expect-sha")
    os.umask(0o077)
    root = ROOT / "staging" if args.staging else ROOT
    require(pwd.getpwuid(os.getuid()).pw_name == "k1taru" and root.resolve() == root,
            "expected Portfolio state owned by k1taru")
    for directory in (ROOT.parent, ROOT, ROOT / "config", root, root / "config"):
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022,
                f"untrusted installation directory: {directory}")
    origin = subprocess.check_output(["git", "-C", str(ROOT.parent), "remote", "get-url", "origin"],
                                     text=True, timeout=5).strip()
    require(origin.removesuffix(".git") == "https://github.com/K1taru/Portfolio", "unexpected clone origin")
    git = None
    if args.mode != "ready":
        token = private_file(ROOT / "config/actions-token").strip()
        require(token and not any(c.isspace() for c in token), "invalid token")
        git = GitHub(token)
    port = port_from(private_file(root / "config/app.env"), args.staging)
    unit = "portfolio-stage.service" if args.staging else "portfolio.service"
    pull = Pull(root, git, Service(unit, port), args.staging)
    with locked(root):
        for name in ("logs", "releases", "receipts"):
            (root / name).mkdir(exist_ok=True)
        if args.mode == "apply" and not args.staging and not pull.good.exists() and not pull.pending.exists():
            require(args.expect_sha, "first production handoff requires --expect-sha from staging")
            staged = read(ROOT / "staging/last-good.json")
            receipt = Path("receipts") / (args.expect_sha + ".json")
            prepared = read(ROOT / receipt)
            require(staged and staged["sha"] == args.expect_sha and not (ROOT / "staging/pending.json").exists()
                    and prepared and prepared == read(ROOT / "staging" / receipt),
                    "prepared release must match the successful staging receipt")
        pull.run(args.mode, args.expect_sha)
        if args.mode == "apply" and args.expect_sha:
            require(pull.healthy(args.expect_sha), "requested release is not serving; recover the listener")


if __name__ == "__main__":
    try:
        main()
    except BlockingIOError:
        sys.exit("Portfolio pull lock is busy")
    except (KeyError, OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile,
            http.client.HTTPException) as error:
        sys.exit(f"Portfolio pull stopped: {error}")
