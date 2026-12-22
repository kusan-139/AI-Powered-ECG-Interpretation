# Phase 7A · Private Docker web app

**New laptop?** Start with [manual installation or one-command setup](LAPTOP_SETUP.md). This page describes an already provisioned private Windows installation. See [Vercel and remote access](VERCEL.md) for link options.

Use PowerShell 7 as the Windows user who owns the staging settings. Run from the existing repository on D. This is a second private Flask and Waitress instance for research use. It uses CPU inference and the existing Supabase `ecg_staging` schema. It shares real staging accounts, quotas, the email queue, review data and training requests with the Windows app. Use Verify for disposable tests. The Windows GPU worker, scheduled backups and Windows monitoring remain separate. The Docker instance uses local project help.

## Run and verify

```powershell
Get-PSDrive D
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Build
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Verify
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Start
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Status
Invoke-RestMethod -NoProxy http://127.0.0.1:8092/api/ready
Invoke-RestMethod -NoProxy http://127.0.0.1:8092/api/workflow | ForEach-Object { $_ | Select-Object name,available }
```

Open [sign in](http://127.0.0.1:8092/signin) or [the owner dashboard](http://127.0.0.1:8092/admin). Use the existing staging account. Owner MFA still applies. Cookies are shared between ports on 127.0.0.1. Use a separate browser profile when comparing the two instances.

- Build uses the local Linux daemon and the pinned Python 3.13 base. Only the allowlisted source, static assets and hash-locked dependencies enter the build. Initial downloads require access to Docker Hub, PyPI and the official PyTorch wheel host.
- Verify runs migrations in disposable PostgreSQL 17 on an internal network, with temporary credentials and no published ports. It starts the real container entry point with a restricted database role. It tests synthetic accounts, owner MFA, permissions, help, both ECG tasks, linked reports, comparisons, attribution and signed feedback. Its exit trap removes the temporary project. It records the tested Docker image ID in `.runtime/docker/reports/verified-image.txt`.
- Start checks the tested image ID before provisioning. After a rebuild run Verify again. Stop an existing Docker instance before replacing it. After a reboot or WSL shutdown run Start again. Cold startup can take over a minute. A healthy container and a successful Windows readiness probe are required.
- Status shows Docker state. Check `/api/ready` and the seven workflow entries too. The existing Windows monitor on 8091 does not probe 8092. For a failure, check available D space, Supabase reachability, the CA file, WSL localhost forwarding and any port conflict. Do not weaken TLS or expose a public port to fix a local connection.

## Storage and permissions

Phase 7B adds a separate `Benchmark` action for the same verified image. See the [capacity protocol](CAPACITY.md) before using the results to select a host.

Use the launcher for every action. Plain Windows Docker commands may target another engine. The launcher checks the registered WSL location for `ECG-Docker-D`, its D-drive virtual disk and Linux filesystem before use. It selects that distro's local Unix socket. Images, layers, build cache, Docker logs and Linux Python dependencies live under the engine in `.runtime/docker/engine/ext4.vhdx` on D. Docker Desktop's C-drive disk is separate. Windows and WSL manage their own OS files, memory and swap. Keep the D drive above the project's 5 GiB low-space alert with additional room for rebuilds, backups and training. Do not delete or copy the live VHDX.

The app runs as UID 10001 with a read-only root filesystem, dropped capabilities, capped logs and temporary memory mounts. Compose publishes 127.0.0.1 only. Keep this service private. Do not forward the port. The four existing model directories under `runs/ptbxl` and `runs/mitbih` are mounted read-only, alongside the read-only staging candidate directory. Verify additionally requires the existing `runs/phase6-smoke/ptbxl.csv`, `runs/phase6-smoke/mitbih.xml` and `.runtime/ptbxl-500.csv` fixtures. See the [prediction examples](REFERENCE.md#predict-from-powershell-7) to recreate the 500 Hz CSV from the local dataset.

Start requires the existing Windows DPAPI files in the owner-only `.runtime/staging` folder for the restricted web URL, receipt signing key and owner TOTP secret. It also reads SMTP settings if configured. The public CA in `.runtime/accounts/supabase-prod-ca-2021.crt` is mounted read-only at `/run/supabase.crt`. Only the CA path in the in-memory connection URL changes. PostgreSQL still uses verify-full. The launcher pipes web settings over stdin to a one-time tmpfs file, which the server unlinks after loading. No secrets are passed as build arguments or Compose environment entries. Keep Docker administration and the repository restricted to trusted users. Do not mount the root .env, the worker credentials, or the Docker socket into the web container.

## Update dependencies deliberately

For a dependency change, edit `docker/requirements.in` and review origins, hashes and the vulnerability scan before using a new lock. From the project root, after confirming the D distribution with Status, resolve Linux wheels as follows.

```powershell
wsl.exe -d ECG-Docker-D --cd "$PWD" --exec sh -c 'docker --host unix:///var/run/docker.sock run --rm -v "$PWD/docker/requirements.in:/requirements.in:ro" -v "$PWD/.runtime/docker/reports:/out" python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 python -m pip install --disable-pip-version-check --no-cache-dir --dry-run --ignore-installed --only-binary=:all: --report /out/resolved.json -r /requirements.in'
if ($LASTEXITCODE) { throw 'Linux dependency resolution failed' }
& .\.venv-local\Scripts\python.exe docker/lock.py
```

Repeat Build and Verify. Preserve the previous release source, lock and checkpoint identities before updating. The tested image ID is a local consistency check. It cannot establish trust in a modified checkout or a compromised Docker administrator.

## Stop or roll back

```powershell
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action Stop
Invoke-RestMethod -NoProxy http://127.0.0.1:8091/api/ready
```

Return to the existing [Windows app](http://127.0.0.1:8091/signin). Stop removes only the private Compose service and its network. Database records remain in staging. There is no automatic model promotion, migration against Supabase, public endpoint or GPU worker replacement in this step.
