# Deploy Portfolio

Portfolio has two independent deployments. Vercel builds from Git. The Pi downloads a verified GitHub Actions artifact and serves it through the existing Cloudflare Tunnel. Both use the Next.js App Router static export. `SITE_URL` and `SITE_INDEXABLE` are compiled into the export. `PORT` belongs to the local static server.

## Vercel quick start

1. Import **K1taru/Portfolio** from Git. Set **Root Directory** to **Client**, select **Next.js**, and select **Node.js 26.x**. Keep the default install, build and output settings. The repository supplies `Client/vercel.json`, the lockfile, the build script and the Node engine constraint.
2. Use `main` as the production branch and `development` for previews. In both environments set `SITE_URL=https://portfolio.k1taru.space` and `SITE_INDEXABLE=false`. Redeploy after changing these build values. Keep the Vercel hostname separate while the tunnel owns the primary hostname. The indexable Pi build uses `true`.
3. Open a preview directly at `/projects/raspy-monitor/`, refresh it, request a referenced static asset and a missing page, and inspect the HTML canonical link and `noindex` metadata. The primary origin should appear in canonical URLs, the sitemap, social image URLs, `/llms.txt` and `/portfolio.json`. Vercel needs only the Git integration and build settings above.

## How a Pi release qualifies

The hosted **Build portfolio / verify** job in `.github/workflows/ci.yml` checks PRs and pushes to `development` and `main`. It builds once with Node 26, tests the export and server, and publishes only on a successful first-attempt owner push to `main`. The artifact is `portfolio-<full-sha>-attempt-1`. Its files are the export at `Client/out/`, `scripts/serve.mjs`, and a manifest identifying the run, build settings and file digests. The Pi needs the Node runtime and Python 3.11+ standard library. All npm installation and compilation happen on the hosted runner.

The puller checks current public `main`, workflow ID `330482427`, workflow path, source repository, both actors, event, branch, SHA, attempt and outcome. It downloads the single matching unexpired artifact by ID, uses a fresh unauthenticated request for the signed storage URL, checks the GitHub digest over the ZIP, and verifies its contents before installation. A failed first run or expired artifact needs a new reviewed commit. Temporary or invalid downloads leave the selected release in place. [Hosted workflow](https://github.com/K1taru/Portfolio/actions/workflows/ci.yml)

### Verify changes locally

Run from the repository root. Standalone tests use temporary directories, fake GitHub responses, and loopback listeners. The packaged server test starts Node through the same relative entry point and symlinked working directory as the app unit.

```bash
(cd Client && nvm use && npm ci && npm run lint && npm run typecheck &&
  SITE_URL=https://portfolio.k1taru.space SITE_INDEXABLE=true npm run build)
nvm use 26
node --test Client/tests/*.test.mjs scripts/*.test.mjs
python3 -B -m unittest discover -s scripts/pi -p 'test_*.py'
systemd-analyze --user verify scripts/pi/*.service scripts/pi/*.timer
```

Run actionlint and ShellCheck when available. Scope Node discovery as shown so ignored legacy tests under `ARCHIVE/` stay out of the current project checks. Before merging, demonstrate a deliberately failing PR check, confirm the Pi SHA stayed fixed, and correct the PR. As a separate owner-approved repository change, protect `main` with the existing `verify` check. Use an owner merge and confirm both run actors are `K1taru`.

## Pi migration from IAM-K1taru

Perform host operations locally as `k1taru` at the **Pi console**. The validated legacy baseline was `87b84794e8fef7907a14d4bf877098aa0de34916`. Its [hosted run](https://github.com/K1taru/Portfolio/actions/runs/46287448551) passed and had zero artifacts. The running Node v26.13.1 system service served `Client/out` from `~/srv/IAM-K1taru` on `127.0.0.1:3009`. The homepage SHA-256 was `ab4b47b7c080ba15f332dd856c6d0a59c62c87f8579d4c5d0703c8cbc1cb35da`. The untracked `dist/` had different contents.

### 1. Inventory, freeze the old poller and prove recovery

**Before the migration reaches main**, inspect the current site, system units and installed paths. Check the legacy origin privately, the effective app/deploy commands, drop-ins, sudoers, token permissions, the two tunnel services’ hostname routing, and free disk space. Confirm which tunnel serves `portfolio.k1taru.space` and its exact origin. Verify `ss -ltnp`, a public homepage GET and a loopback GET. Record any extra app configuration or mutable files. Preserve untracked files and existing worktree registrations. Check for collisions with the new clone and unit names. Reconfirm `Linger=yes`, Python 3.11+, `ss`, the exact executable in `portfolio.service`, and room for the backup, retained releases and 768 MiB temporary headroom.

```bash
legacy="$HOME/srv/IAM-K1taru"
systemctl show iam-k1taru.service -p MainPID -p WorkingDirectory -p EnvironmentFiles
systemctl list-timers --all iam-k1taru-deploy.timer
git -C "$legacy" worktree list
git -C "$legacy" status --short --branch
readlink -f "$legacy/Client/out"
loginctl show-user k1taru -p Linger
df -h "$HOME/srv"
sudo systemctl disable --now iam-k1taru-deploy.timer
systemctl show iam-k1taru-deploy.service -p ActiveState -p SubState -p Result
```

Wait for an in-flight oneshot to finish. Leave the legacy app enabled and running. In Bash, run the following backup block and proceed only on success. Privately include any extra mutable files or recovery settings identified above. The snapshot stays on the Pi. It can restore a failed release while the Pi storage survives.

```bash
umask 077
backup="$HOME/srv/backups/portfolio/$(date -u +%Y%m%dT%H%M%SZ)"
(
  set -eu -o pipefail
  install -d -m 700 "$backup/Client/out" "$backup/scripts"
  systemctl is-active --quiet iam-k1taru.service
  test "$(systemctl show iam-k1taru-deploy.service -p ActiveState --value)" = inactive
  git -C "$legacy" rev-parse HEAD > "$backup/legacy-sha"
  readlink -f "$legacy/Client/out" > "$backup/export-target"
  cp -aL "$legacy/Client/out/." "$backup/Client/out/"
  install -m 600 "$legacy/scripts/serve.mjs" "$backup/scripts/serve.mjs"
  install -m 600 "$legacy/.env" "$backup/app.env"
  stat -c '%U %G %a %n' "$legacy/.env" > "$backup/env-ownership"
  for unit in iam-k1taru.service iam-k1taru-deploy.service iam-k1taru-deploy.timer; do
    systemctl cat "$unit" > "$backup/$unit.effective"
    systemctl show "$unit" -p UnitFileState -p FragmentPath -p DropInPaths > "$backup/$unit.state"
  done
  curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:3009/ |
    sha256sum | cut -d' ' -f1 > "$backup/legacy-homepage.sha256"
  test "$(sha256sum "$backup/Client/out/index.html" | cut -d' ' -f1)" = "$(cat "$backup/legacy-homepage.sha256")"
)
```

Record that the old deploy timer was enabled before freezing it. Keep the old unit files, token, sudoers rule, checkout and release directory in place. On a **confirmed unused** loopback port (example `13009`), start the saved copy in another console using the exact Pi node binary. Verify status, matching homepage bytes, a project direct URL and a 404. Stop this test process with Ctrl-C before reusing the port.

```bash
(cd "$backup" && HOST=127.0.0.1 PORT=13009 "$HOME/.nvm/versions/node/v26.13.1/bin/node" scripts/serve.mjs)
```

### 2. Install from a reviewed owner release

After the freeze, merge the reviewed migration. Save its SHA, successful run URL and attempt, artifact ID and GitHub digest. Clone alongside the legacy checkout. Run the following only after confirming these destinations are free. Use a fine-grained token scoped to **Portfolio** with Actions read and Deployments write. Keep it out of app.env, shell arguments and logs. The public branch lookup requires no contents-write permission.

```bash
install -d "$HOME/srv/source"
git clone https://github.com/K1taru/Portfolio.git "$HOME/srv/source/Portfolio"
cd "$HOME/srv/source/Portfolio"
git rev-parse HEAD
umask 077
chmod go-w .
install -d -m 700 .deploy/{config,tools} .deploy/staging/config "$HOME/.config/systemd/user"
install -m 600 scripts/pi/{pull,github,release}.py .deploy/tools/
install -m 600 "$backup/app.env" .deploy/config/app.env
install -m 600 "$backup/legacy-homepage.sha256" .deploy/config/legacy-homepage.sha256
touch .deploy/config/actions-token
chmod 600 .deploy/config/actions-token
nano .deploy/config/actions-token
units="$HOME/.config/systemd/user"
install -m 600 scripts/pi/portfolio{,-pull}.service scripts/pi/portfolio-pull.timer "$units/"
```

Compare the clone/tool revision with the reviewed commit before installing. The new app.env is a private copy of the legacy root-owned `0644` file. Confirm its single assignments for `PORT=3009`, `SITE_URL=https://portfolio.k1taru.space` and `SITE_INDEXABLE=true`. Preserve other reviewed production settings. In future, update installed tools explicitly from a reviewed checkout while the timer is paused and the oneshot is idle.

### 3. Stage the actual pull oneshot on loopback

Use a free staging port different from 3009. These commands generate a staging app unit and temporarily point the installed **portfolio-pull.service** at staging. The app, pointer, known-good, pending state and logs are separate. Staging reads GitHub artifacts and skips GitHub Deployment writes. Keep the new timer disabled.

```bash
stage_port=13009
sed "s/^PORT=.*/PORT=$stage_port/" .deploy/config/app.env > .deploy/staging/config/app.env
chmod 600 .deploy/staging/config/app.env
sed 's|Portfolio/.deploy/|Portfolio/.deploy/staging/|g' scripts/pi/portfolio.service > "$units/portfolio-stage.service"
install -d "$units/portfolio-pull.service.d"
cat > "$units/portfolio-pull.service.d/staging.conf" <<'UNIT'
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -B %h/srv/source/Portfolio/.deploy/tools/pull.py apply --staging
UNIT
systemctl --user daemon-reload
python3 -B .deploy/tools/pull.py inspect --staging
python3 -B .deploy/tools/pull.py dry-run --staging
systemctl --user start portfolio-pull.service
systemctl --user show portfolio-pull.service -p Result -p ExecMainStatus
journalctl --user -u portfolio-pull.service -n 30 --no-pager
cat .deploy/staging/last-good.json
curl --noproxy '*' -fsS "http://127.0.0.1:$stage_port/" | sha256sum
```

Record the first staging SHA as A. Use a second reviewed qualifying owner push B to exercise rollback on this same staging installation. Once B passes hosted checks, record its full SHA from `inspect --staging`. Set `candidate_sha` to that verified SHA. The following **staging-only** condition makes candidate B fail at startup while A can still start.

```bash
install -d "$units/portfolio-stage.service.d"
printf '[Service]\nExecStartPre=/usr/bin/test ! %%h/srv/source/Portfolio/.deploy/staging/current -ef %%h/srv/source/Portfolio/.deploy/staging/releases/%s\n' "$candidate_sha" > "$units/portfolio-stage.service.d/rehearsal.conf"
systemctl --user daemon-reload
systemctl --user start portfolio-pull.service
```

Expect this invocation to fail. Verify A is active and healthy, `last-good.json` names A, the journal and JSONL show the rollback, B is in `held.json`, and production still serves its legacy hash. Remove only the staging fault drop-in, reload systemd and reset the staging unit’s failed/start-limit state if necessary. After checking the held SHA is B, remove **only** `.deploy/staging/held.json` to authorize the staging retry. Run the same oneshot twice and confirm B becomes healthy, then the second run leaves its PID intact. Check all published project direct URLs, including notes, linked assets, sitemap/canonicals, social card, robots, 404, `/portfolio.json` and `/llms.txt`. Save the stage evidence and compare the build settings in `.deploy/staging/current/manifest.json` with production.

### 4. Hand off port 3009

Keep the legacy app serving until the following preparation succeeds. Confirm the tunnel origin, the saved legacy restore, stage results, no pending operation, latest owner run and artifact evidence. Recheck the public site. Stop the staging app and remove only the temporary staging override from the production pull unit.

```bash
systemctl --user stop portfolio-stage.service
rm "$units/portfolio-pull.service.d/staging.conf"
systemctl --user daemon-reload
systemctl --user cat portfolio-pull.service
python3 -B .deploy/tools/pull.py inspect
python3 -B .deploy/tools/pull.py dry-run
python3 -B .deploy/tools/pull.py prepare
```

Check that the prepared production receipt matches the **same SHA, run and digest** rehearsed on staging. The on-Pi release now contains the tested bytes. Schedule the short port handoff from the console. The initial apply must be pinned to that rehearsed SHA (see command below). Keep both deploy timers stopped until the handoff succeeds.

```bash
if sudo systemctl stop iam-k1taru.service; then
  if ! python3 -B .deploy/tools/pull.py apply --expect-sha "$candidate_sha"; then
    if python3 -B .deploy/tools/pull.py ready --expect-sha "$candidate_sha"; then
      echo 'The candidate is healthy. Inspect pending state and reconcile reporting before enabling the timer.'
    else
      systemctl --user stop portfolio.service
      sudo systemctl enable --now iam-k1taru.service
      echo 'Verify the legacy homepage and follow first-handoff recovery.'
    fi
  fi
fi
```

If readiness fails, use first-handoff recovery immediately. If only the final report failed, keep the healthy candidate serving and rerun the pull oneshot to reconcile the pending status. On success, verify `portfolio.service` owns port 3009, the local homepage hash matches the manifest, the public route works and GitHub shows production success. Enable the user app at boot, disable the old system app at boot, and run the now-production oneshot twice. Confirm its no-change run succeeds and preserves the PID.

```bash
systemctl --user enable portfolio.service
sudo systemctl disable iam-k1taru.service
systemctl --user start portfolio-pull.service
systemctl --user show portfolio.service -p MainPID
systemctl --user start portfolio-pull.service
systemctl --user show portfolio.service -p MainPID
systemctl --user enable --now portfolio-pull.timer
systemctl --user list-timers portfolio-pull.timer
```

### Recovery and reporting

* **First handoff:** stop the new timer and user app, then `sudo systemctl enable --now iam-k1taru.service`. Disable the new app’s boot enablement if set. Verify the original listener, saved homepage hash, and public route. If a first-handoff transaction or first known-good exists, run `python3 -B .deploy/tools/pull.py confirm-legacy` from the new clone. It verifies the actual legacy PID, checkout and saved bytes, reports failure for that attempt, and holds the rejected commit. Keep the old deploy timer frozen while investigating. If the gate stopped before any transaction, restoring the old listener is sufficient.
* **Later releases:** an unsuccessful activation automatically restores and verifies the previous release. To revert an accepted release, stop the pull timer, wait for the oneshot to finish, and run `python3 -B .deploy/tools/pull.py rollback`. Verify the public site and known-good SHA, then resume the timer when appropriate. A held head is skipped until a new reviewed main commit. Release files and receipts remain available for recovery.
* **Interruption or outage:** inspect `.deploy/pending.json`, `current`, `last-good.json`, `logs/deploy.jsonl` and the user journal. A pending operation is reconciled under the lock before another can apply. A failed rollback keeps pending state, reports `error` and blocks automatic promotion. Repair the cause, then use `rollback` to retry restoration. A missed final status is retried on a later poll. GitHub unavailability before activation leaves the current site serving. Keep private backups of app config, tools, verified releases/receipts, and unit settings outside the clone.
* **Reporting:** the Pi creates a deployment for the exact commit with environment `production` and payload source `portfolio-pull`. It sends `in_progress` before switching, `success` after durable known-good and local readiness, `failure` after verified rollback and `error` for uncertain state. An unsuccessful hosted build has no Pi deployment attempt. [Production deployment history](https://github.com/K1taru/Portfolio/deployments)
* **Retirement:** after a verified new timer cycle and recovery check, retire the old deploy timer/oneshot, restart-only sudoers grant and legacy token after checking their consumers. Keep the pinned legacy recovery copy through the rollback window. The repository’s old scripts and templates are retained until that cutover has been confirmed. Keep legacy GitHub Pages transitions separate from this migration.

### Enroll Portfolio in Raspy Monitor

After verifying production and the pull oneshot, install the descriptor as `k1taru` from the new clone. Confirm the clone, `.deploy` and `config` are real directories owned by the operator and protected from group/world writes. Install a regular `0600` file.

```bash
install -m 600 scripts/pi/monitor.json .deploy/config/monitor.json
```

On the next dashboard poll, select **Portfolio**. Check `ci.yml`, `portfolio.service`, `portfolio-pull.service`, `portfolio-pull.timer`, the 2xx readiness GET on `127.0.0.1:3009/`, selected and known-good SHAs, and recent local events. Compare Actions with the hosted run and the reported deployment with GitHub. The descriptor starts with `allow_pull: false`. Once the installed oneshot passed staging, a no-change production run, and the fields above agree, edit the private descriptor and set `allow_pull` to JSON boolean `true`. Verify a signed-in administrator with a valid CSRF token can queue the fixed unit and a viewer cannot. Each project timer continues independently of the dashboard. [Enrollment contract v1](https://github.com/K1taru/Raspy-Monitor/blob/main/setup/CICD-DASHBOARD.md#enrollment-contract-v1)
