# ECG Research on a new laptop

Use this guide to run a local copy, sign in, upload synthetic ECGs, and shut it down. It covers **x64 Windows with D and WSL 2**. There is also a [Linux route](#linux). For the owner's already configured private installation see [existing installation](#existing-installation). For an internet address see [Vercel and the application URL](VERCEL.md).

**Already built the demo on this PC?** From the project root run `powershell.exe -NoProfile -File .\start.ps1`. This reuses the existing laptop image without building. If it is already running, use Status instead. For a first installation complete steps 1 and 2, then choose **3A** or **3B**.

## Choose your destination

| Goal | What to run | Where to open it |
|---|---|---|
| Try the project on a new laptop | Automatic or manual instructions below | [Local patient demo](http://127.0.0.1:18092/signin) |
| Use existing private staging accounts on the configured PC | [Private HTTPS](PRIVATE_HTTPS.md) | [Private sign-in](https://localhost:8443/signin) |
| Let another person use a browser without installing the app | [Set up a hosted application first](VERCEL.md) | Your own approved HTTPS domain, optionally linked from Vercel |

**What the laptop setup gives you.** Docker runs the real Flask and Waitress service, CPU PyTorch inference and a temporary PostgreSQL 17 instance. It creates one synthetic Patient login and runs three upload tests. Use only the supplied synthetic files. Closing the browser leaves the demo running. Stopping the database, restarting the engine or restarting Windows loses the demo data. No production users, doctor verification, owner MFA enrollment, email, cloud chatbot, Windows recovery task, training worker or public access is provisioned here. No real Supabase, Google, SMTP or Vercel keys are required for the demo.

## 1. Prepare Windows once

1. Use a supported 64-bit Windows 11 laptop with an Intel or AMD processor, current Windows updates and an actual local D drive. The CPU wheel is pinned for Linux x86-64. Windows on ARM, Apple Silicon and Windows containers are outside this recipe. A GPU is unnecessary. For a new installation allow 16 GB RAM and 15 GB free disk space as planning estimates. The script checks a 5 GiB minimum before a build. Leave space for WSL growth.
2. Open **Task Manager → Performance → CPU** and check that virtualization is enabled. If disabled, enable Intel VT-x or AMD-V/SVM in the laptop firmware following the manufacturer’s instructions. On a managed laptop ask the administrator for WSL 2 access.
3. Open **Windows Terminal → PowerShell** as administrator. If WSL 2 is already working, skip installation. Otherwise run the following and restart Windows when prompted.

```powershell
wsl.exe --install --no-distribution
```

4. After restarting, open a **normal 64-bit PowerShell** using the Windows account that will run the app. Update WSL if needed. Check the version and registered distributions. An empty distribution list is expected on a new PC. If a command requests elevation, use an administrator window for that Windows step only.

```powershell
wsl.exe --update
wsl.exe --version
wsl.exe --status
wsl.exe --list --verbose
Get-PSDrive D | Select-Object Name, @{Name='FreeGiB';Expression={[math]::Round($_.Free/1GB,2)}}
```

5. Use a network that can reach Alpine Linux, Docker Hub, PyPI and the PyTorch CPU wheel host over HTTPS. You need Internet for first installation. Use a trusted checkout. The scripts run Docker commands as root inside the dedicated WSL system.

The Windows procedure installs **Docker Engine inside WSL 2**. Docker Desktop, a separate Ubuntu install, local Python, pip, Node, CUDA and VS Code are optional. The installer uses the project’s `.runtime\docker\engine\ext4.vhdx` on D for the distribution, Linux dependencies, containers, images and build cache. Windows controls its own WSL components, registry, swap and system caches. This procedure does not move Windows or guarantee zero OS writes on C. Leave other Docker installations alone. The dedicated engine has a separate image list. See Microsoft's [WSL commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands) and [custom distribution imports](https://learn.microsoft.com/en-us/windows/wsl/use-custom-distro).

## 2. Get the correct project and models

A clone of [the project repository](https://github.com/kusan-139/AI-Powered-ECG-Interpretation) includes the inference checkpoints. If you received a separate source-only copy, obtain the matching authorized inference bundle before starting. You do not need to download raw training datasets, fit new models or copy somebody else's Docker disk. Treat checkpoints, per-example prediction files and memberships as restricted research artifacts. Transfer only where authorized by the project and dataset terms.

### Preparing a copy on the original machine

The maintainer can use the example below from the project root, after reviewing the listed directories for private additions and confirming recipient authorization. It creates a **private, unencrypted** laptop archive on D. Use a restricted encrypted location and an approved private transfer method. Skip this step if you received a prepared archive. This package is for inference and the guides. Keep the complete development repository for training or production administration.

```powershell
$bundle = 'D:\ECG-laptop-private.tar.gz'
if (Test-Path -LiteralPath $bundle) { throw 'Choose a fresh archive name.' }
$parts = @(
  'setup.ps1','start.ps1','stop.ps1','status.ps1','scripts/setup/Setup-EcgLaptop.ps1','.dockerignore','.gitattributes','Dockerfile','compose.yaml',
  'docker/compose.env','docker/requirements.lock','docker/laptop.sh','docker/laptop.yaml','docker/laptop.py',
  'api','src','frontend','supabase/migrations','examples/synthetic-ecg',
  'runs/ptbxl/workflow-v1','runs/ptbxl/paired-v1','runs/ptbxl/benchmark-v1','runs/mitbih/benchmark-v1',
  'docs','vercel-link'
)
tar.exe -czf $bundle --exclude=__pycache__ --exclude=*.pyc --exclude=.env* --exclude=*.dpapi --exclude=*.key --exclude=*.pem --exclude=*.sqlite* @parts
if ($LASTEXITCODE) { throw 'Archive creation failed. Do not share it.' }
tar.exe -tf $bundle
Get-FileHash -Algorithm SHA256 -LiteralPath $bundle
```

Review the file list. Send the SHA-256 digest through a trusted separate channel. Never upload this archive to Vercel, a public repository or a public file share. Do not copy `.env`, `.runtime`, encrypted Windows secrets, account databases, backups, private uploads, signing keys or virtual environments.

### On the receiving laptop

Save the archive to D. Compare the entire digest with the maintainer’s value **before** extracting. Stop if they differ. Choose a new permanent folder. If you already have the source and all four matching model directories, change to that root and skip extraction.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath D:\ECG-laptop-private.tar.gz
```

```powershell
if (Test-Path D:\ECG) { throw 'Use an empty new destination.' }
New-Item -ItemType Directory -Path D:\ECG
tar.exe -xzf D:\ECG-laptop-private.tar.gz -C D:\ECG
if ($LASTEXITCODE) { throw 'Extraction failed.' }
Set-Location D:\ECG
Get-ChildItem -Force
```

Check the layout. The directory should contain `Dockerfile` directly. If the archive came with a nested folder, change into that folder. Keep this path fixed after WSL import. Do not put it in OneDrive, a junction or a network share.

```text
D:\ECG\
  setup.ps1   start.ps1   status.ps1   stop.ps1
  scripts\setup\Setup-EcgLaptop.ps1   Dockerfile   compose.yaml   .dockerignore
  docker\               api\         frontend\      src\
  supabase\migrations\               examples\synthetic-ecg\
  runs\ptbxl\workflow-v1\lock-with-optional.json
  runs\ptbxl\paired-v1\reports.json
  runs\ptbxl\benchmark-v1\fitted\seed-42\checkpoint.pth
  runs\mitbih\benchmark-v1\fitted\seed-42\checkpoint.pth
```

The paths above are landmarks. Keep **all files** in the four release directories, including protocols, locks, reports, checkpoints and compressed prediction evidence. The web app verifies file identities. Do not reformat source or convert line endings. Never use an untrusted model file.

## 3A. Automatic setup in one line

From that root, after the Windows and file prerequisites above, run this in a private PowerShell window.

```powershell
powershell.exe -NoProfile -File .\setup.ps1
```

This is also the command for a fresh demo after you stop it. It checks D and the model layout, imports a checksum-pinned Alpine distribution if absent, installs the Docker packages as needed, starts the local daemon, builds `ecg-research:laptop`, prepares the temporary database with the repository migrations, starts the restricted web service, tests it and prints the sign-in details. The first build can take several minutes. Keep the terminal open until **Windows loopback check passed**. Then continue to [step 4](#first-login). Do not repeat the manual setup on a running demo.

If Windows blocks scripts, inspect `Get-ExecutionPolicy -List` and review the downloaded code and its digest. On a personal laptop where local scripts are permitted you can use `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned`, unblock just the trusted file with `Unblock-File -LiteralPath .\scripts\setup\Setup-EcgLaptop.ps1` and run `& .\scripts\setup\Setup-EcgLaptop.ps1` in that same window. Respect organization policy. Never disable script checks machine-wide.

## 3B. Manual Docker installation and setup

Follow steps 1 and 2, then use this path **instead of** 3A. All commands run in the same normal PowerShell window from the project root. You can perform only the engine steps automatically with `.\scripts\setup\Setup-EcgLaptop.ps1 -Action Engine` and skip to step 4 of this section.

1. Check for `ECG-Docker-D` using `wsl.exe --list --verbose`. If present for this exact folder, skip steps 2 and 3. A machine can only use one distribution under that name per Windows user. If its disk is elsewhere, return to that original path. Never unregister an existing distribution to resolve a name conflict.
2. For a **new** distribution download the same [Alpine x86-64 mini root filesystem](https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/) used by the launcher. Verify the archive and import it as WSL version 2.

```powershell
$root = (Get-Location).Path
if ($root -notlike 'D:\*') { throw 'Use a project on D.' }
$folder = Join-Path $root '.runtime\docker'
$engine = Join-Path $folder 'engine'
if (Test-Path $engine) { throw 'Existing engine folder. Check WSL registration first.' }
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$name = 'alpine-minirootfs-3.25.1-x86_64.tar.gz'
$archive = Join-Path $folder $name
Invoke-WebRequest -UseBasicParsing "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/$name" -OutFile $archive
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne 'b1382140c8e6c1b83d2aa7a1e2f1ea96d049110e9e75f79ea64af63ec0fa5a53') { throw 'Checksum mismatch' }
wsl.exe --import ECG-Docker-D $engine $archive --version 2
if ($LASTEXITCODE) { throw 'Import failed.' }
wsl.exe --list --verbose
```

3. Install Docker Engine, the Compose plugin and Buildx in this new Linux system. Imported Alpine uses root for this setup.

```powershell
wsl.exe -d ECG-Docker-D --exec apk add --no-cache ca-certificates docker docker-cli-compose docker-cli-buildx
if ($LASTEXITCODE) { throw 'Check the Alpine repository connection.' }
```

4. Start Docker and verify the client and server. The project script starts `dockerd` on a local Unix socket and checks the storage device. Expect `linux/x86_64`, `/var/lib/docker` and a recent Compose supporting [`!reset`](https://docs.docker.com/reference/compose-file/merge/).

```powershell
& .\scripts\setup\Setup-EcgLaptop.ps1 -Action Engine
wsl.exe -d ECG-Docker-D --exec docker version
wsl.exe -d ECG-Docker-D --exec docker compose version
wsl.exe -d ECG-Docker-D --exec docker info --format '{{.OSType}}/{{.Architecture}} {{.DockerRootDir}}'
```

5. Build the CPU web image. The Dockerfile installs pinned Python 3.13 dependencies from `docker/requirements.lock` and runs `pip check`. Models stay in read-only mounts. A build does not train or download ECG models.

```powershell
& .\scripts\setup\Setup-EcgLaptop.ps1 -Action Build
wsl.exe -d ECG-Docker-D --exec docker image inspect ecg-research:laptop --format '{{.Id}}'
```

6. Start the isolated project. This step uses the image from step 5, launches PostgreSQL, installs the schema and generates fresh credentials. It provisions web settings through standard input to a temporary memory mount. Use the project command so the normal web process gets those settings within its 90-second window. Plain `docker compose up` targets another configuration.

```powershell
& .\start.ps1
& .\status.ps1
```

<a id="first-login"></a>
## 4. Sign in and upload an ECG

1. Wait for the catalog and three prediction success messages. The script prints the username `demo` and a different random password for each run. Keep it private. Do not send a screenshot of the terminal. If you lose it, stop and start the disposable session again.
2. Open [http://127.0.0.1:18092/signin](http://127.0.0.1:18092/signin) in a fresh private browser profile. Keep this separate from staging. Browsers can share cookies between ports on the same host. Use the printed login. **Sign up** and **Forgot password** require real mail configuration, which is deliberately absent here.
3. From the dashboard choose the task and the rate for the matching file below. The files are under `examples\synthetic-ecg\`. Use CSV, mV and the preselected research export source where shown. Leave optional patient context blank. Click the page’s prediction button. Expect a simplified Patient result. A synthetic outcome has no clinical meaning.
4. Repeat with the other files. PTB-XL supports switching between CNN + Transformer, CNN + BiLSTM and ResNet1D. The optional 500 Hz BiLSTM metadata mode belongs to verified researchers. The demo account cannot use the admin dashboard.

| File | Task and setting | Samples per lead | Expected leads |
|---|---|---:|---|
| `synthetic-ptbxl-100hz.csv` | PTB-XL, 100 Hz, full 10-second record | 1,000 | I, II, III, AVR, AVL, AVF, V1–V6 |
| `synthetic-ptbxl-500hz.csv` | PTB-XL, 500 Hz, full 10-second record | 5,000 | Same 12 leads |
| `synthetic-mitbih-360hz.csv` | MIT-BIH, 360 Hz, presegmented beat | 200 | MLII and V1 |

Keep the supplied `time_s` column and header. Changing the selector does not convert a waveform to another rate. The startup checks submit real multipart requests to both prediction endpoints with the synthetic files. They check the two default Transformer rates, the MIT-BIH beat, the seven-item catalog and patient access restrictions. They do not measure accuracy or test every model against a dataset.

## 5. Check, stop and restart

Use a second PowerShell window at the same project root while the demo is running.

```powershell
& .\status.ps1
Invoke-RestMethod http://127.0.0.1:18092/api/ready
Invoke-RestMethod http://127.0.0.1:18092/api/workflow | ForEach-Object { $_ | Select-Object name,available }
```

Expect `ready`, seven available configurations and two running containers. Health may briefly read `starting`. Only `127.0.0.1:18092` is published. PostgreSQL's internal `5432/tcp` has no host mapping.

| Operation | PowerShell from the root |
|---|---|
| End the session, including its temporary database | `& .\stop.ps1` |
| Start a new session with the same local image | `& .\start.ps1` |
| Rebuild after a source update and run | Stop first, then `powershell.exe -NoProfile -File .\setup.ps1` |
| Reuse the original PC's previously verified private image for a demo | After Stop on that PC only, `& .\scripts\setup\Setup-EcgLaptop.ps1 -UseVerifiedImage` |

Stop keeps the image, model files, WSL disk and build cache. It acts on the `ecg-laptop` Compose project only. Closing a lid or allowing Windows to sleep can interrupt requests. After power loss run Status, then Stop and Start if stale demo containers remain. Never delete the engine folder, unregister WSL, run system-wide Docker cleanup or change another project’s port to reset the demo.

<a id="existing-installation"></a>
## 6. Existing installation and persistent accounts

On the original, already provisioned computer, open PowerShell 7 under its original Windows account in the full checkout. Run `& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus`. For regular use open [private HTTPS](https://localhost:8443/signin) using the configured local certificate trust. If stopped, follow [private HTTPS startup and trust checks](PRIVATE_HTTPS.md) and [monitoring and recovery](PRIVATE_CONTINUITY.md). The separate Windows instance uses port 8091. The separate private Docker HTTP service on 8092 is optional and may be stopped. Neither is needed for this demo.

For a **new persistent deployment**, use the full repository. Follow [database installation](OPERATIONS.md#fresh-installation-in-a-dedicated-database) in a new authorized environment, including distinct migration, web and worker database roles, the schema choice, an independently provisioned owner with MFA, SMTP and protected signing secrets. Verify registration, recovery and doctor approval in staging. See [production gates](PRODUCTION.md) and the [hosting guide](VERCEL.md). Keep the [GPU worker](GPU_WORKER.md) separate. Do not attach a real database to the demo scripts or reuse its temporary login. The [existing private Docker launcher](DOCKER.md) needs local DPAPI provisioning and test fixtures that are specific to the original environment.

<a id="linux"></a>
## 7. Linux alternative

For a native x86-64 Ubuntu host, follow [Docker's Ubuntu installation procedure](https://docs.docker.com/engine/install/ubuntu/) for the official apt repository and packages `docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin`. Follow its conflict checks before changing an existing Docker installation. Use a recent rootful Engine with the local Unix socket and Compose supporting `!reset`. Confirm `sudo docker version` and `sudo docker compose version`. Inspect the trusted scripts first. From the extracted project root use the same model bundle and run the commands below in order. The middle command shows the active services. Stop only when finished.

```sh
sudo sh docker/laptop.sh up
sudo sh docker/laptop.sh status
# Open http://127.0.0.1:18092/signin on this Linux laptop.
sudo sh docker/laptop.sh stop
```

Manual equivalents are `sudo sh docker/laptop.sh build` and `sudo sh docker/laptop.sh start`. Linux manages its own Docker storage. For the D-drive requirement on Windows use the WSL path above. A [Docker Desktop installation](https://docs.docker.com/desktop/setup/install/windows-install/) alone does not register `ECG-Docker-D`. The Windows script intentionally avoids switching to a different daemon.

## 8. Troubleshooting

| Symptom | Next steps |
|---|---|
| WSL missing, outdated or error `0x80370102` | Check firmware virtualization and Windows Virtual Machine Platform. Complete Windows updates, run `wsl.exe --update` and restart after enabling WSL. Confirm `wsl.exe --version`. |
| An engine exists elsewhere or the disk is missing | Check `wsl.exe -l -v`, the Windows user and the original absolute project path. Return to the registered copy. Do not move a live VHDX. |
| Insufficient space on D | Build and Up require at least 5 GiB free. If the laptop image is already built and current, use `-Action Start` with at least 1.5 GiB free. Stop and Status remain available below the warning threshold. Check disk usage before any new install or rebuild. |
| Alpine checksum failed or an APK index cannot be reached | Check the official release, network, time and corporate proxy. Quarantine a partial download after checking its exact path. Re-fetch the verified archive. For repository timeouts retry `-Action Engine` once connectivity works. Keep TLS and package verification enabled. |
| Engine cannot start | Run `wsl.exe -d ECG-Docker-D --exec tail -n 40 /var/log/ecg-docker.log` locally. Check free D space and Docker package installation. Do not share unredacted logs. |
| Unknown `!reset` or Docker cannot connect | Check the Compose version **inside** the named distribution. Use a supported Compose plugin and the Engine action. Preserve loopback-only port bindings. |
| Python wheel unavailable or hash mismatch | Check x86-64, the network, Docker Hub, PyPI and `download-r2.pytorch.org`. Restore the matching Dockerfile and lock. Never remove hash checks. |
| Models missing or marked unavailable | Check all four release trees and the exact matching source revision, including line endings. Re-extract the trusted archive into a separate folder to compare files. Do not edit report IDs or checksums. |
| Port 18092 in use or demo already exists | Run Status. For your previous demo run Stop then Start. Otherwise check `Get-NetTCPConnection -LocalPort 18092 -State Listen` and resolve the conflict with its owner. |
| Windows cannot connect but internal tests passed | Check `Test-NetConnection 127.0.0.1 -Port 18092`, proxy exclusions for loopback, WSL localhost forwarding, firewall and VPN policy. Use HTTP for the demo and HTTPS for the private URL. Never open Windows inbound ports just to fix loopback. |
| Sign-in failed, token expired or a form returned 403 | Open the exact address in a fresh profile. Use the latest demo password and reload the sign-in form. Avoid mixing `localhost` with `127.0.0.1`. |
| Another laptop cannot reach the link | Each device's loopback points back to itself. Install locally there or use [an approved hosted link](VERCEL.md). |
