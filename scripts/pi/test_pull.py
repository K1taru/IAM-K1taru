import contextlib
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import zipfile

from github import GitHub, select_run
from pull import Pull, locked, port_from, read
from release import REPO, WORKFLOW, WORKFLOW_ID, identity, pack

A, B = "a" * 40, "b" * 40


class HostedTests(unittest.TestCase):
    def test_run_gate(self):
        run = dict(id=12, workflow_id=WORKFLOW_ID, path=WORKFLOW, event="push", status="completed",
                   conclusion="success", head_branch="main", head_sha=A, run_attempt=1,
                   actor={"login": "K1taru"}, triggering_actor={"login": "K1taru"},
                   repository={"full_name": REPO}, head_repository={"full_name": REPO})
        self.assertEqual(select_run([run], A), run)
        for key, value in dict(workflow_id=2, path="other.yml", head_branch="development", head_sha=B,
                               event="pull_request", status="queued", conclusion="failure", run_attempt=2,
                               actor=None, triggering_actor={"login": "other"}, repository={}, head_repository={}).items():
            with self.subTest(key=key):
                self.assertIsNone(select_run([dict(run, **{key: value})], A))

    def test_artifact_binding(self):
        git = GitHub("fixture")
        item = dict(id=5, name=f"portfolio-{A}-attempt-1", expired=False, size_in_bytes=10,
                    digest="sha256:" + "1"*64, workflow_run=dict(id=12, head_sha=A, head_branch="main"))
        listing = dict(total_count=1, artifacts=[{"id": 5}])
        with patch("github.select_run", return_value={"id": 12}):
            for count in (0, 2):
                git.api = Mock(side_effect=[{"workflow_runs": []}, dict(listing, total_count=count)])
                with self.assertRaises(ValueError):
                    git.candidate(A)
            for bad in (dict(expired=True), dict(name="other"), dict(id=10), dict(digest=None),
                        dict(workflow_run=dict(id=99, head_sha=A)), dict(workflow_run=dict(id=12, head_sha=B))):
                git.api = Mock(side_effect=[{"workflow_runs": []}, listing, dict(item, **bad)])
                with self.assertRaises(ValueError):
                    git.candidate(A)
            git.api = Mock(side_effect=[{"workflow_runs": []}, listing, item])
            self.assertEqual(git.candidate(A)["artifact"], 5)

    def test_storage_request_and_zip_digest(self):
        git = GitHub("fixture")
        data = b"downloaded fixture"
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        with TemporaryDirectory() as directory:
            for idx, expected in enumerate((digest, "sha256:" + "0"*64)):
                redirect = HTTPError("api", 302, "", {"Location": "https://storage.example/blob"}, None)
                git.opener.open = Mock(side_effect=[redirect, io.BytesIO(data)])
                guard = contextlib.nullcontext() if idx == 0 else self.assertRaisesRegex(ValueError, "ZIP digest")
                with guard:
                    git.download(dict(artifact=12, digest=expected), Path(directory)/str(idx))
                requests = [call.args[0] for call in git.opener.open.call_args_list]
                self.assertEqual(requests[0].get_header("Authorization"), "Bearer fixture")
                self.assertIsNone(requests[1].get_header("Authorization"))

    def test_reporting_recovers_operation_and_preserves_other_deployments(self):
        git = GitHub("fixture")
        txn = dict(sha=A, run=12, operation="fixture-operation")
        other = dict(id=5, sha=A, environment="production", payload={"source": "vercel"})
        own = dict(other, id=6, payload={"source": "portfolio-pull", "operation": txn["operation"]})
        git.api = Mock(side_effect=[[other], {"id": 6, "sha": A}, [other, own]])
        self.assertEqual(git.deployment(txn), 6)
        body = git.api.call_args_list[1].args[1]
        self.assertEqual(body["ref"], A)
        self.assertFalse(body["auto_merge"])
        self.assertEqual(body["required_contexts"], [])
        self.assertEqual(git.deployment(txn), 6)
        git.api = Mock(side_effect=[[], {"state": "success"}, [{"state": "success"}]])
        git.status(6, "success")
        self.assertFalse(git.api.call_args_list[1].args[1]["auto_inactive"])
        git.status(6, "success")
        self.assertEqual(git.api.call_count, 3)

    def test_production_and_stage_port(self):
        config = "SITE_URL=https://portfolio.k1taru.space\nSITE_INDEXABLE=true\nPORT=3009"
        self.assertEqual(port_from(config, False), 3009)
        with self.assertRaises(ValueError):
            port_from(config, True)


class FixtureGit:
    def __init__(self):
        self.sha = A
        self.statuses = []
        self.extra = {}
        self.wrong_manifest = False
        self.record_error = None
        self.after_download = None

    def head(self):
        return self.sha

    def candidate(self, sha):
        return dict(sha=sha, run=1 if sha == A else 2, artifact=42, digest="fixture")

    def download(self, build, target):
        metadata = identity(B if self.wrong_manifest else build["sha"], build["run"])
        with TemporaryDirectory() as temp:
            src = Path(temp)
            (src/"scripts").mkdir()
            (src/"Client/out").mkdir(parents=True)
            (src/"scripts/serve.mjs").write_text("server")
            (src/"Client/out/index.html").write_text(build["sha"])
            (src/"Client/out/404.html").write_text("missing")
            release = src/"bundle"
            pack(src, release, metadata)
            with zipfile.ZipFile(target, "w") as bundle:
                for path in release.rglob("*"):
                    if path.is_file():
                        bundle.write(path, path.relative_to(release))
                for name, value in self.extra.items():
                    bundle.writestr(name, value)
        if self.after_download:
            self.sha = self.after_download

    def deployment(self, txn):
        return 42

    def status(self, deployment, state):
        if self.record_error == state:
            raise OSError("reporting unavailable")
        self.statuses.append(state)


class PullTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("logs", "releases", "receipts"):
            (self.root/name).mkdir()
        self.git = FixtureGit()
        self.service = Mock()
        self.bad = set()
        self.service.healthy.side_effect = lambda path, digest: path.name not in self.bad
        self.pull = Pull(self.root, self.git, self.service, False)

    def test_dry_run_and_staging(self):
        self.pull.run("inspect")
        self.pull.run("dry-run")
        self.assertFalse(list((self.root/"releases").iterdir()))
        self.service.restart.assert_not_called()
        self.pull.staging = True
        self.pull.run("apply")
        self.assertEqual(self.git.statuses, [])

    def test_invalid_archive_or_stale_main(self):
        self.git.extra["../outside"] = "fixture"
        with self.assertRaises(ValueError):
            self.pull.run("apply")
        self.git.extra.clear()
        self.git.wrong_manifest = True
        with self.assertRaises(ValueError):
            self.pull.run("apply")
        self.git.wrong_manifest = False
        self.git.after_download = B
        with self.assertRaisesRegex(ValueError, "advanced"):
            self.pull.run("apply")
        self.service.restart.assert_not_called()
        self.assertEqual(self.git.statuses, [])

    def test_stale_at_switch(self):
        self.git.head = Mock(side_effect=[A, A, B])
        with self.assertRaisesRegex(ValueError, "advanced"):
            self.pull.run("apply")
        self.service.restart.assert_not_called()
        self.assertEqual(self.git.statuses, ["in_progress", "error"])

    def test_overlap_and_noop(self):
        with locked(self.root), self.assertRaises(BlockingIOError), locked(self.root):
            self.fail("second lock acquired")
        self.pull.run("prepare")
        self.pull.run("apply")
        self.pull.run("apply")
        self.service.restart.assert_called_once()
        self.assertEqual(self.git.statuses, ["in_progress", "success"])

    def test_manual_rollback_holds_failed_head(self):
        self.pull.run("apply")
        self.git.sha = B
        self.pull.run("apply")
        self.pull.run("rollback")
        self.pull.run("apply")
        self.assertEqual(read(self.pull.good)["sha"], A)
        self.assertEqual(self.service.restart.call_count, 3)

    def test_failed_health_and_rollback(self):
        self.pull.run("apply")
        self.git.sha = B
        self.bad.add(B)
        with self.assertRaisesRegex(ValueError, "previous healthy"):
            self.pull.run("apply")
        self.assertEqual(read(self.pull.good)["sha"], A)
        self.assertEqual(self.git.statuses[-1], "failure")
        self.assertFalse(self.pull.pending.exists())

    def test_failed_rollback_blocks_then_recovers(self):
        self.pull.run("apply")
        self.git.sha = B
        self.service.restart.side_effect = lambda: self.bad.update((A, B))
        with self.assertRaisesRegex(ValueError, "rollback readiness"):
            self.pull.run("apply")
        self.assertEqual(self.git.statuses[-1], "error")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.pull.run("apply")
        self.bad.clear()
        self.service.restart.side_effect = None
        with self.assertRaisesRegex(ValueError, "previous healthy"):
            self.pull.run("rollback")
        self.assertFalse(self.pull.pending.exists())

    def test_interrupted_after_switch(self):
        self.service.restart.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.pull.run("apply")
        self.service.restart.side_effect = None
        self.pull.run("apply")
        self.assertEqual(read(self.pull.good)["sha"], A)
        self.service.restart.assert_called_once()

    def test_reporting_outage(self):
        self.git.record_error = "in_progress"
        with self.assertRaises(OSError):
            self.pull.run("apply")
        self.service.restart.assert_not_called()
        self.git.record_error = None
        self.pull.run("apply")  # close the interrupted pre-switch transaction
        self.git.record_error = "success"
        with self.assertRaises(OSError):
            self.pull.run("apply")
        self.assertEqual(read(self.pull.good)["sha"], A)
        self.pull.run("ready", expected_sha=A)
        with self.assertRaises(ValueError):
            self.pull.run("ready", expected_sha=B)
        self.git.record_error = None
        self.pull.run("apply")
        self.service.restart.assert_called_once()
        self.assertEqual(self.git.statuses[-1], "success")

    def test_first_handoff_stops_on_a_different_head(self):
        with self.assertRaisesRegex(ValueError, "rehearsed SHA"):
            self.pull.run("apply", expected_sha=B)
        self.service.restart.assert_not_called()
        self.assertEqual(self.git.statuses, [])

    def test_only_confirm_legacy_after_verified_first_handoff_restore(self):
        self.bad.add(A)
        with self.assertRaisesRegex(ValueError, "first handoff failed"):
            self.pull.run("apply")
        self.assertEqual(self.git.statuses[-1], "error")
        (self.root / "config").mkdir()
        proof = self.root / "config/legacy-homepage.sha256"
        proof.write_text("8"*64)
        proof.chmod(0o600)
        with patch("pull.Service.healthy", side_effect=[False, True]) as probe:
            with self.assertRaisesRegex(ValueError, "legacy system unit"):
                self.pull.run("confirm-legacy")
            self.pull.run("confirm-legacy")
            self.assertEqual(probe.call_args.args[1], "8"*64)
        self.assertEqual(self.git.statuses[-1], "failure")
        self.assertEqual(read(self.root / "held.json"), {"sha": A})
        self.assertFalse(self.pull.pending.exists())
        self.assertFalse(self.pull.current.is_symlink())

    def test_prepared_release_tamper(self):
        self.pull.run("prepare")
        (self.pull.release(A)/"Client/out/index.html").write_text("changed")
        with self.assertRaisesRegex(ValueError, "file hash"):
            self.pull.run("apply")
        self.service.restart.assert_not_called()


class ReadinessTests(unittest.TestCase):
    def test_real_loopback_listener_owner_and_page_hash(self):
        import subprocess
        import sys
        from pull import Service

        program = """
from http.server import HTTPServer, SimpleHTTPRequestHandler
server = HTTPServer(('127.0.0.1', 0), SimpleHTTPRequestHandler)
print(server.server_port, flush=True)
server.serve_forever()
"""
        with TemporaryDirectory() as directory:
            release = Path(directory)
            page = b"<html>fixture</html>"
            (release / "index.html").write_bytes(page)
            proc = subprocess.Popen([sys.executable, "-c", program], cwd=release, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True)
            try:
                probe = Service("fixture.service", int(proc.stdout.readline()))
                owner = str(proc.pid)
                real_output = subprocess.check_output

                def output(command, **kwargs):
                    if command[0] == "systemctl":
                        return owner
                    return real_output(command, **kwargs)

                with patch("pull.subprocess.check_output", side_effect=output), patch("pull.time.sleep"):
                    digest = hashlib.sha256(page).hexdigest()
                    self.assertTrue(probe.healthy(release, digest))
                    self.assertFalse(probe.healthy(release, "0"*64))
                    owner = "0"
                    self.assertFalse(probe.healthy(release, digest))
            finally:
                proc.terminate()
                proc.wait(timeout=3)
                proc.stdout.close()
