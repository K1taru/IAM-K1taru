"""Read the public owner build and report Portfolio's observed production deployment."""
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from release import MAX_ZIP, REPO, WORKFLOW, WORKFLOW_ID, identity, require

API = f"https://api.github.com/repos/{REPO}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def positive_id(value):
    return type(value) is int and value > 0


def select_run(runs, sha):
    for run in runs:
        if (run.get("head_sha") == sha and run.get("event") == "push" and
                run.get("head_branch") == "main" and run.get("run_attempt") == 1 and
                run.get("status") == "completed" and run.get("conclusion") == "success" and
                run.get("workflow_id") == WORKFLOW_ID and run.get("path") == WORKFLOW and
                all((run.get(k) or {}).get("full_name") == REPO for k in ("repository", "head_repository")) and
                all((run.get(k) or {}).get("login") == "K1taru" for k in ("actor", "triggering_actor")) and
                positive_id(run.get("id"))):
            return run


class GitHub:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, path, body=None, *, public=False):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "portfolio-pull",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if not public:
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            headers["Content-Type"] = "application/json"
        return urllib.request.Request(API + path, headers=headers,
                                      data=None if body is None else json.dumps(body).encode())

    def api(self, path, body=None, *, public=False):
        with self.opener.open(self.request(path, body, public=public), timeout=20) as response:
            raw = response.read(5 * 1024**2 + 1)
        require(len(raw) <= 5 * 1024**2, "oversized GitHub response")
        return json.loads(raw)

    def head(self):
        branch = self.api("/branches/main", public=True)
        sha = branch["commit"]["sha"]
        require(branch["name"] == "main", "unexpected remote branch")
        identity(sha, 1)
        return sha

    def candidate(self, sha):
        runs = self.api(f"/actions/workflows/{WORKFLOW_ID}/runs?branch=main&event=push&head_sha={sha}&actor=K1taru&per_page=50")
        run = select_run(runs["workflow_runs"], sha)
        if run is None:
            return None
        run_id = run["id"]
        name = f"portfolio-{sha}-attempt-1"
        listing = self.api(f"/actions/runs/{run_id}/artifacts?name={name}&per_page=2")
        require(listing["total_count"] == 1 and len(listing["artifacts"]) == 1, "expected one run artifact")
        artifact_id = listing["artifacts"][0]["id"]
        require(positive_id(artifact_id), "invalid artifact ID")
        item = self.api(f"/actions/artifacts/{artifact_id}")
        origin = item.get("workflow_run") or {}
        require(item["id"] == artifact_id and item["name"] == name and item["expired"] is False
                and origin.get("id") == run_id and origin.get("head_sha") == sha
                and origin.get("head_branch") == "main" and 0 < item["size_in_bytes"] <= MAX_ZIP
                and re.fullmatch(r"sha256:[0-9a-f]{64}", item.get("digest") or ""),
                "artifact identity, expiry, size or digest rejected")
        return dict(sha=sha, run=run_id, artifact=artifact_id, digest=item["digest"])

    def download(self, candidate, target):
        req = self.request(f"/actions/artifacts/{candidate['artifact']}/zip")
        try:
            with self.opener.open(req, timeout=20):
                raise ValueError("expected signed artifact redirect")
        except urllib.error.HTTPError as error:
            require(error.code == 302, f"artifact download returned HTTP {error.code}")
            location = error.headers["Location"]
            error.close()
        url = urllib.parse.urlsplit(location)
        require(url.scheme == "https" and url.hostname and not url.username and not url.password,
                "invalid signed download destination")
        # Build an entirely new request. Never forward API credentials or follow more redirects.
        with self.opener.open(urllib.request.Request(location), timeout=30) as src, target.open("xb") as dst:
            digest = hashlib.sha256()
            size = 0
            while chunk := src.read(1024**2):
                size += len(chunk)
                require(size <= MAX_ZIP, "archive too large")
                digest.update(chunk)
                dst.write(chunk)
        require("sha256:" + digest.hexdigest() == candidate["digest"], "artifact ZIP digest mismatch")

    def deployment(self, txn):
        sha, operation = txn["sha"], txn["operation"]
        records = self.api(f"/deployments?sha={sha}&environment=production&per_page=100")
        for record in records:
            payload = record.get("payload")
            if (record.get("environment") == "production" and record.get("sha") == sha and
                    isinstance(payload, dict) and payload.get("source") == "portfolio-pull" and
                    payload.get("operation") == operation and positive_id(record.get("id"))):
                return record["id"]
        data = self.api("/deployments", dict(ref=sha, environment="production", production_environment=True,
                            auto_merge=False, required_contexts=[], payload=dict(source="portfolio-pull",
                            operation=operation, run_id=txn["run"]), description="Portfolio on raspy"))
        require(data.get("sha") == sha and positive_id(data.get("id")), "unexpected deployment response")
        return data["id"]

    def status(self, deployment, state):
        path = f"/deployments/{deployment}/statuses"
        existing = self.api(path + "?per_page=1")
        if not existing or existing[0]["state"] != state:
            result = self.api(path, {"state": state, "environment": "production", "auto_inactive": False})
            require(result.get("state") == state, "deployment status rejected")
