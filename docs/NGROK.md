# Phase 8B · Free ngrok HTTPS and a Vercel link

**Local state** — The project prepares and tests a private gateway, agent configuration and static Vercel page without an ngrok or Vercel account. No account is created, public URL reserved, tunnel opened or site uploaded by the offline check. No new domain purchase is required for this demo.

| Address | Use |
|---|---|
| [Private HTTPS on this PC](https://localhost:8443/signin) | The original staging service, unchanged |
| `https://<assigned-ngrok-host>/open` | The invitation screen and ECG sign-in, available only after Connect |
| `https://<assigned-vercel-name>.vercel.app` | Optional static entry page, available only after deployment |

The [free ngrok plan](https://ngrok.com/docs/pricing-limits/free-plan-limits) includes an account-assigned development domain that stays the same across agent restarts. Sign up using the free HTTP/S plan. The [card verification requirement](https://ngrok.com/docs/faq) applies to raw TCP endpoints. The URL belongs to the account and must be checked in the dashboard. The launcher refuses arbitrary domains and never falls back to a random tunnel. The agent must be online to serve traffic.

**Invite-only research demonstration.** Use synthetic ECGs and dedicated test accounts. ngrok terminates public TLS and handles request contents. The local inspection UI and request inspection are disabled. Review provider data handling and dashboard logging before any live use. Do not use this path for real patient files, real identity evidence, clinical work or unrestricted public registration. The free plan has a browser warning and usage limits. Check the current limits before sharing. The documented limits at implementation included 1 GB outbound and 20,000 HTTP requests per month. Loading a page can create many requests. Large assets, comparisons, explanations and repeated downloads consume quota. Electricity, network access, optional paid services and quota upgrades are separate costs.

## What runs where

```text
Vercel static page → browser opens the fixed HTTPS ngrok domain
    → ngrok agent inside Docker → pinned local HTTPS on 127.0.0.1:9443
    → NGINX → Waitress on 127.0.0.1:8080 → invitation → ECG account
```

The two loopback addresses are inside the dedicated Docker network namespace. There are no published Docker ports in this stack. The public service, when explicitly activated, uses the existing protected Supabase `ecg_staging` web connection, mail configuration and read-only model artifacts. It shares staging users, quotas, reviews, email and training requests with the private site. The Windows GPU worker remains separate. Confirm this scope and exclude real data before activating. The local rehearsal uses isolated PostgreSQL and temporary users instead.

This is a separate option alongside [Cloudflare Access](GATEWAY.md). A shared invitation does not provide Cloudflare's per-person identity controls. Keep invitations limited to trusted participants and require each to use their own ECG account. The app still decides permissions and requires owner MFA. The invitation alone grants no application role. Keep both the private HTTP services and the laptop demo off the internet. Never point `ngrok http` directly at their ports.

## Start here

| Who are you? | What to do |
|---|---|
| Owner using this project's provisioned Windows computer | Gather the two ngrok values below. Choose **A** for the one-command setup or **B** for each step. Both use the same Docker stack. |
| Invited visitor following a published link | Follow the [visitor instructions](VISITOR.md). Use a browser and an invitation. You need no server software or provider account. |
| Someone installing a local copy from the project bundle | Follow [laptop installation](LAPTOP_SETUP.md). A separate local demo runs with `powershell.exe -NoProfile -File .\scripts\setup\Setup-EcgLaptop.ps1`. It has no shared accounts or public URL. |
| Another operator publishing their own installation | First obtain the full authorized release, set up [the D-drive Docker engine](LAPTOP_SETUP.md), [verified private image and fixtures](DOCKER.md), and independently provision [database, email, owner MFA and protected Windows settings](OPERATIONS.md). The hosting launcher relies on the original staging layout. The portable demo package alone is insufficient. Do not copy the owner's encrypted files. |

### What to get and where it goes

1. Visit [ngrok signup](https://dashboard.ngrok.com/signup), create or sign in to a free account, and complete any verification. Use the same account or team for the domain and the token. Skip generic installation instructions on the dashboard. This project runs the Linux agent in Docker on D. You do not need to install a second Windows agent or run `ngrok config add-authtoken`.
2. Open [Domains](https://dashboard.ngrok.com/domains). Locate the automatically assigned **Dev Domain**. Copy the hostname, including its suffix. For example, if you see `https://sample-name.ngrok-free.app` enter only `sample-name.ngrok-free.app`. The example is illustrative. Use your own hostname. Copy no port, slash or path. No DNS purchase, CNAME record or IP address is needed.
3. Open [Your Authtoken](https://dashboard.ngrok.com/get-started/your-authtoken). Use **Copy** for the agent authtoken, or select an agent credential in [Authtokens](https://dashboard.ngrok.com/authtokens). Copy just its value when the local hidden prompt appears. If the page shows a full command, do not paste that command. Skip the REST API Keys page. Never share the authtoken or store it in chat, the project `.env`, source files, Vercel settings or a screenshot.
4. Create or sign in to [Vercel](https://vercel.com/signup). Use your own account so you can manage future deployments. Choose Hobby if eligible for personal, non-commercial use. The browser upload in step 5 requires no Vercel API token, GitHub account, CLI installation or environment variables.

| Value | Where you enter it | Where it lives afterward | Who needs it |
|---|---|---|---|
| ngrok hostname | Hostname prompt | Encrypted enrollment and public link in the generated page | Host and visitors |
| ngrok **agent authtoken** | Hidden local prompt only | Windows user-bound `.runtime\staging\ngrok\account.dpapi` | Host only |
| Invitation username `guest` and generated password | Browser authentication prompt at the ngrok host | Password manager and same encrypted enrollment | Invited testers only |
| ECG app username and password | ECG sign-in form | Each tester manages their own account | Individual tester |
| Vercel production URL | Copy from Vercel after deployment | Vercel dashboard and the link you distribute | Invited testers |

### Open the correct folder

Use the Windows user who owns the installation. Open a private PowerShell terminal with no screen sharing or transcription. Start in this repository's root. On the current machine run the following.

```powershell
Set-Location -LiteralPath 'D:\ecg-research'
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
Get-Item .\scripts\setup\Setup-EcgTunnel.ps1, .\scripts\deployment\Invoke-EcgNgrok.ps1, .\compose.yaml
wsl.exe --list --verbose
```

Expect the files above and the `ECG-Docker-D` distribution at version 2. The project launcher can start a stopped engine. Reopen this folder and reset `$pw` in every new session when using the manual commands. Keep the terminal private until you save the generated invitation.

## A. One-command Docker and ngrok setup

**Recommended when you want to save credentials and have the remaining Phase 8B checks performed later.** Run this from the project root.

```powershell
& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\setup\Setup-EcgTunnel.ps1
```

1. Wait for Prepare, the isolated Docker rehearsal and task verification. The first run can take several minutes. If a check fails the sequence stops.
2. Paste your hostname and press Enter. Then paste the ngrok agent authtoken into the hidden prompt and press Enter. The token should never appear as plain text. Clear the clipboard and any saved clipboard history afterward.
3. The script creates the DPAPI file, displays a newly generated invitation password once and exports the single-page site. Save this password separately in your password manager. The invitation username is `guest`. Losing the invitation requires rotation using Configure.
4. Expect `Local setup complete` and the Vercel folder path. On a repeat run, the existing enrollment is reused. If recovery is already enabled the launcher reports status and leaves it alone. The default command never opens a new tunnel. It verifies local configuration and cannot prove that ngrok will accept a credential.
5. Verify just the file names and publication state. Do not print the contents of the DPAPI file.

```powershell
Test-Path .runtime\staging\ngrok\account.dpapi
Get-ChildItem -Force .runtime\docker\ngrok\vercel-site | Select-Object Name,Length
Test-Path .runtime\staging\ngrok\enabled.sha256
```

After first-time local enrollment expect `True`, only `index.html`, then `False`. You can now tell the maintainer **“ngrok configured locally, Vercel account ready.”** No credentials or password are needed in a message. A Vercel site does not exist until the upload in step 5.

**Offline check only** — no enrollment, no prompts and no public connection. Prepare can download the pinned agent if it is missing.

```powershell
& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\setup\Setup-EcgTunnel.ps1 -CheckOnly
```

**One-command activation for the host** — only after approving remote exposure of the staging service described below. This command runs the same setup, prompts if enrollment is missing, starts Docker and connects ngrok. Successful startup enables future automatic recovery. Vercel upload remains a separate, explicit browser action.

```powershell
& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\setup\Setup-EcgTunnel.ps1 -EnableTunnel
```

After activation go to [live verification](#4-verify-the-live-hostname-before-sharing) and then [Vercel](#5-connect-vercel). There is no need to configure a second agent. For the equivalent manual sequence use section B.

## B. Manual Docker and ngrok setup

Use these steps instead of section A. Run commands individually and stop if one fails. Docker runs the ngrok agent as a separate service alongside the web app and NGINX. All three share a private network namespace. The project supplies the agent with the exact HTTPS hostname, an internal TLS address and a trusted certificate. You do not need to find your laptop's IP, share a port or paste a raw Docker command into ngrok.

## 1. Prepare or repeat the offline checks on D

Use the original D-drive checkout and the Windows user who owns the existing private Docker setup. You need the verified `ecg-research:phase7a` image, the PostgreSQL and NGINX images, the original staging fixtures, the model bundle and project PowerShell 7. See [Docker verification](DOCKER.md) if those are missing. From the repository root run the following.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Prepare
& $pw -NoProfile -File .\scripts\setup\Setup-EcgLaptop.ps1 -Action Engine
wsl.exe -d ECG-Docker-D --exec docker version
wsl.exe -d ECG-Docker-D --exec docker compose version
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Check
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Status
```

- Prepare uses the [official Linux amd64 download](https://ngrok.com/download/linux) in `.runtime\docker\ngrok` on D. The pinned build is 3.39.16. Prepare checks the downloaded archive and binary against the recorded SHA-256 values. The official stable download can change. If a new version appears, verify the release and update pins deliberately before repeating the checks.
- Check validates both Compose configurations, runs the actual ngrok binary's config and CLI checks on an internal network, starts temporary application services and tests a local rendering of the landing page. It checks TLS, authentication, allowed hostname, the last proxy address, sign-in, model evidence, uploads, comparisons, attribution, signed feedback, HTTP 429 and an interrupted gateway. The agent never connects to its provider during Check.
- Expect `Offline ngrok passed` and cleanup. The evidence directory is printed under `.runtime\docker\reports\ngrok-<UTC>-<pid>`. View `check.log`, `version.txt`, `identity.txt` and `memory.txt`. The successful identity becomes `verified-ngrok.txt`. A change to the checked assets requires a new successful Check.
- Status shows the `ecg-ngrok` project and the last local task heartbeat. Empty services and `inactive` are expected before enrollment. This is independent of the existing private app.

## 2. Save the hostname and authtoken locally

Use the hostname and token from the same ngrok account described above. Run Configure once in a private window. Repeating this step rotates the invitation. Skip it if the one-command enrollment already succeeded.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
$domain = Read-Host 'Your assigned ngrok hostname only'
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Configure -Hostname $domain
```

Save the one-time invitation password printed by Configure in your password manager. The invitation username is `guest`. At this stage no tunnel is open. The hostname, agent credential and random invitation are encrypted together using the current Windows user's DPAPI protection in `.runtime\staging\ngrok\account.dpapi`. The script generates one static page under `.runtime\docker\ngrok\vercel-site`. Reconfiguration after Stop replaces the previous enrollment and rotates the invitation. Do not transfer the Windows credentials or engine disk.

## 3. Automatic startup and explicit activation

The local Windows task is called **ECG Research - ngrok demo recovery**. To install it on the provisioned host or verify its existing definition run this once.

```powershell
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action InstallTask
Get-ScheduledTaskInfo -TaskName 'ECG Research - ngrok demo recovery'
```

It runs as the signed-in Windows user with limited privileges at sign-in and every five minutes. The task executable, scripts, encrypted configuration and status file are on D. Windows manages its own Task Scheduler records. The task does no Docker work until successful explicit activation. Configure by itself does not enable automatic startup. No existing ECG task is replaced.

**The next command will expose the invitation-protected staging service to the internet.** Only run it when the owner has reviewed the staging data, recovery plan, invitation distribution, provider limits and live test scope. Ensure the account's assigned domain has no other active agent.

```powershell
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Connect -EnableTunnel
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Status
```

Connect checks the local release identity, starts the isolated gateway and supplies settings over standard input to memory-backed mounts. The agent checks the private TLS certificate and invitation challenge before connecting. It explicitly requests the configured HTTPS URL. The first public probe sends no credentials and expects a 401 invitation challenge with the current instance's random identifier. Only a successful start writes the recovery marker. The provider may return a warning, quota page or another error. A failed startup is rolled back. Review the provider dashboard and check the exact domain, authtoken, network and free limits if this happens.

The agent handles temporary transport reconnects. Docker's local health checks and the five-minute task provide recovery if the application or agent stops. A healthy local process is not proof that the external route is still available. A user must sign in to Windows after reboot. The computer must stay on, awake and connected. No pre-login service, forced restart, automatic Windows sign-in or external uptime monitor is installed.

## 4. Verify the live hostname before sharing

### Local credential index and repeatable HTTPS check

Use the existing owner-only `.env` in the project root on D. Preserve its previous contents. Keep it out of Docker, Vercel, Git and screenshots. See the [non-secret example](../.env.example) for the credential index. The operator can keep the following four settings there, replacing the example hostname with the exact assigned hostname. Leave the last value empty until Vercel is live. Use plain values without quotes.

```dotenv
ECG_NGROK_HOST=your-assigned-host.ngrok-free.dev
ECG_NGROK_ACCOUNT_FILE=.runtime/staging/ngrok/account.dpapi
ECG_VERCEL_SITE_DIR=.runtime/docker/ngrok/vercel-site
ECG_VERCEL_ORIGIN=
```

The account file holds the encrypted token and guest invitation. The optional `ECG_STAGING_*_FILE` settings inventory encrypted credentials on this machine. Changing an inventory path does not rotate a secret. Use the existing setup commands for rotation. Update the hostname after re-enrollment and redeploy the generated page if its link changes. The check reads only the hostname, account path and optional Vercel origin. It uses the fixed export directory and runs under the same Windows identity that performed enrollment.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\testing\Test-EcgPublicLink.ps1
```

With a blank Vercel origin this checks the local export and live ngrok route. The probe checks the gateway instance before sending the guest invitation over HTTPS, refuses redirects and verifies the sign-in page, cookie settings, protected admin route, hidden readiness endpoint and model catalog. It submits no account password or recording.

### Verify public predictions with synthetic recordings

Only the staging operator should run this command. It needs an active gateway, the saved production alias, the D-drive Python environment, and the existing private database administrator connection for the same Supabase project. Run it only with approval to create and remove a temporary Patient in `ecg_staging`.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\testing\Test-EcgPublicPredictions.ps1 -TemporaryStagingPatient
```

The HTTP client downloads the actual public Vercel page, checks every byte against the export, follows the verified anchor, and checks the gateway identity before using the guest invitation. The script creates a randomly named synthetic Patient, signs in with the ordinary form and CSRF tokens, and uploads only the three hash-checked synthetic CSVs. No mail, credential application, doctor approval or feedback is generated. It tests the six PTB-XL defaults and MIT-BIH, including ResNet1D at 500 Hz with height and weight blank. It checks that the Patient cannot see admin, reviews or the optional research mode. It signs out, removes only the matching temporary Patient, and checks for remaining sessions. Avoid interrupting this process. If cleanup cannot be confirmed, investigate the specific `ecg_probe_` staging account before retrying. Never delete by prefix.

Read the newest `.runtime\docker\reports\public-predictions-*.json`. The timings cover upload, inference and response transfer on an established connection. Each is a single observation. A Patient response identifies the PTB-XL candidate. Its published checkpoint hash is checked against the local release lock separately. MIT-BIH uses the beat contract. The check does not expose researcher-only scores, perform clinical validation or measure accuracy.

### Verify automatic recovery after a Windows restart

Run the following on the signed-in host after a healthy scheduled ngrok check. The observer is separate from the recovery task and cannot start the tunnel. Arm once per experiment.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\monitoring\Test-EcgTunnelBoot.ps1 -Action Arm
```

Save work and choose **Restart** in Windows during the agreed maintenance window. Sign back into the same Windows account. Leave the PC awake and online for up to 20 minutes. Let the existing recovery tasks run automatically. Avoid opening Docker, running Connect or manually triggering the recovery task during observation.

```powershell
& .\.runtime\staging\task-pwsh\pwsh.exe -NoProfile -File .\scripts\monitoring\Test-EcgTunnelBoot.ps1 -Action Status
```

The limited sign-in task **ECG Research - public link restart check** runs once per armed test and does no work after completion. Its private report is `.runtime\staging\ngrok\boot-observation.json`. A pass requires a later full boot, a new healthy agent, and two consecutive successful five-minute recovery checks with fresh heartbeats, the same agent start time and a successful public HTTPS probe at each check. Result archives use `boot-<record>-<armed>.json`. The times are Unix seconds. `waiting` means no confirmed outcome. `needs_review` or `changed_release` requires checking the scheduled task, network, enrollment and deployment before a new test. An ordinary wake or manual agent restart cannot count as a Windows reboot.

### Independent browser checks

1. Use a phone on cellular data to visit the exact `https://<assigned-ngrok-host>/open`. The free ngrok warning may appear. Check the hostname before continuing.
2. Cancel the browser authentication prompt and confirm access is denied. Repeat with a wrong invitation, then use `guest` and the generated invitation password. The browser continues to the ordinary sign-in page on that same domain.
3. Test the existing Patient, verified Researcher and owner controls with authorized synthetic accounts. Confirm owner MFA, rejection of unauthorized reports, normal sign-out and a fresh browser denial. Browsers may retain HTTP Basic credentials after app logout. Close the private profile to clear the outer invitation session.
4. Use the synthetic [sample ECG files](../examples/synthetic-ecg) at 100, 500 and 360 Hz. Verify the reports and metadata controls and ensure private records do not appear in browser caches or tunnel inspection.
5. During an approved maintenance window, verify the same address after a full Windows restart and sign-in. Record the task result and recheck the site externally. A manual Stop deliberately opts out of recovery.

## 5. Connect Vercel

The generated page links to `/open`. The browser then navigates to the ngrok hostname. Sign-in, account cookies, form submissions, ECG uploads and predictions stay on that hostname. Vercel serves only the entry page.

1. Check the output from Configure. It must contain exactly one `index.html` with the correct `https://<assigned-ngrok-host>/open` link. Read the link before sharing it. Run the following in the project root.

```powershell
Get-ChildItem -Force .runtime\docker\ngrok\vercel-site
Select-String -LiteralPath .runtime\docker\ngrok\vercel-site\index.html -SimpleMatch 'href='
```

2. If the file is missing, regenerate it with the exact enrolled hostname. Skip this when the file is already correct.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
$domain = Read-Host 'The same assigned hostname you configured'
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Export -Hostname $domain
```

3. Sign in to [Vercel](https://vercel.com/login) under your own account and open [Vercel Drop](https://vercel.com/drop). This method publishes your landing page to production. Proceed only after verifying the remote gateway and approving the link for sharing.
4. In File Explorer open the project folder and navigate into `.runtime\docker\ngrok`. Drag **only the vercel-site folder** onto Vercel Drop. Alternatively choose that folder in your browser. Never upload the ngrok directory, repository, template from `vercel-link`, ZIP, credentials, model files or ECGs.
5. Pick the team or personal scope and a project name such as `ecg-research-link`. Leave the page as a static site. No build command or environment variables are needed. Click **Deploy**. See [Vercel Drop instructions](https://vercel.com/docs/drop).
6. When the project is **Ready**, click **Visit**. Open the project's **Settings → Domains** and copy the stable [production domain](https://vercel.com/docs/domains/working-with-domains), for example `https://ecg-research-link.vercel.app`. The exact name may have a suffix. Avoid a dashboard link or a preview-specific build URL.
   Run `& $pw -NoProfile -File .\scripts\testing\Test-EcgPublicLink.ps1 -VercelOrigin 'https://ecg-research-link.vercel.app'` with your actual production URL. The page must match the local export. If it passes, save that HTTPS origin without a trailing slash in `ECG_VERCEL_ORIGIN` in the local `.env`. Future checks without arguments will verify both hosts. No invitation or application credentials go to Vercel.
7. Test the production URL in a private browser on another network. Confirm that **Open workspace** goes to your exact ngrok hostname and the invitation prompt appears. If Vercel asks visitors to sign in, review the project's [deployment protection](https://vercel.com/docs/deployment-protection) and team policy. Keep the ngrok invitation and app login enabled.
8. Share the stable Vercel address, expected ngrok hostname and [visitor instructions](VISITOR.md) with invited testers. Deliver the guest password separately through an approved private channel. Never distribute the agent authtoken.
9. To update the same non-Git project, sign in to Vercel and drop the replacement folder onto the **existing project**. Dropping it on the general Drop page creates another project. A restart needs no Vercel update while the development hostname stays the same. If it changes, remove the old link first, reconfigure, recheck and publish the new folder.

**Optional Git workflow.** Create a separate [GitHub repository](https://github.com/new). Upload only the generated `index.html` at its root using [Add file → Upload files](https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository?platform=windows). On [Vercel New Project](https://vercel.com/new), import only the link repository, select **Other**, serve the root, leave build and install commands empty and deploy. Future production-branch pushes trigger deployments. Choose one publishing method.

## 6. Troubleshooting

| What you see | What to check |
|---|---|
| PowerShell cannot find the launcher or private runtime | Check the current directory with `Get-Location`. Use the full provisioned project on D and the original Windows user. The portable laptop archive runs only the separate local demo. |
| Rehearsal failed before the token prompt | Check free D space, WSL, the verified web image, the model directories and the newest test report. Fix the failing check first. |
| Hostname rejected | Use the single assigned DNS name from Domains. Remove the scheme, path, port, quotes and spaces. Do not use the Vercel domain here. |
| Hidden prompt seems blank | Paste the agent token once and press Enter. The script intentionally hides input. Do not paste it at a normal PowerShell prompt. |
| Invalid agent credential, duplicate endpoint or startup timeout | Confirm the token and development domain belong to the same account, check [ngrok usage](https://dashboard.ngrok.com/usage), and check for another agent using that endpoint. Run Stop before changing enrollment. |
| Lost or exposed invitation | Stop the tunnel, repeat manual Configure to rotate the invitation and reconnect only after review. Revoke an exposed agent token in ngrok too. |
| Vercel loads but the workspace is unavailable | Test the exact HTTPS address ending in `/open` directly. Check Status, host power, internet, ngrok quota and the hostname in the uploaded file. A working landing page alone does not confirm the backend is online. |
| The browser shows the old link | Check the production address, inspect the generated page, and deploy the corrected folder to the existing project. |

## 7. Stop, revoke and roll back

```powershell
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Stop
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Status
Get-Content .runtime\staging\ngrok\watch.json
```

Stop removes the recovery marker and tears down just the ngrok project. It preserves local enrollment and other ECG services. The task will return to inactive. If a control operation is in progress, wait for it to finish and retry. To remove the task entirely after Stop, run `Unregister-ScheduledTask -TaskName 'ECG Research - ngrok demo recovery' -Confirm`. If credentials are exposed, immediately revoke the agent credential in the provider dashboard and disable public access. Remove the Vercel page, rotate the invitation, invalidate affected app sessions and review audit events. Removing the page alone cannot disable the tunnel. Use [the production recovery plan](PRODUCTION.md) for database or application incidents.
