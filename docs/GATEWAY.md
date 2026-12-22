# Phase 8A · Docker gateway and Cloudflare Tunnel

**Current state — offline rehearsal only.** No public domain has been chosen. No tunnel has been registered, no DNS record changed and no traffic published. The existing [private HTTPS gateway](PRIVATE_HTTPS.md) continues to serve the original Windows installation. The laptop demo, worker, monitoring task and Vercel link are separate.

## Reproduce the local checks

Use the full repository on D, the Windows account that owns its registered `ECG-Docker-D` WSL 2 distribution and the project copy of PowerShell 7. Run from the root. No Cloudflare login, tunnel credential, SMTP password or staging database access is needed for Check.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Prepare
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Check
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Status
```

- **Prepare** downloads the Linux x86-64 [cloudflared 2026.12.2 binary](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2) and [PyJWT 2.15.1 wheel](https://pypi.org/project/PyJWT/2.15.1/) into `.runtime\docker\cloudflared` on D. It verifies each SHA-256 before accepting a file. Existing valid dependencies are reused. Never disable the hash checks. Review updates and change the pins together in the PowerShell and shell launchers and the key test.
- **Check** uses the existing verified `ecg-research:phase7a` image, pinned NGINX image, PostgreSQL 17 image, the existing [private Docker verification](DOCKER.md) fixtures and models. It checks the D engine, validates the future deployment configuration, and creates a unique internal test network with zero published ports. The connector runs offline CLI checks. It never runs a tunnel in this mode. PostgreSQL, users, TLS material, signing keys, receipts and reviews are disposable. Model mounts are read-only. No real patient data should be supplied.
- Expect `Offline gateway passed` followed by cleanup. Evidence lives in the printed `.runtime\docker\reports\gateway-<UTC>-<pid>` folder. Inspect `check.log`, `memory.txt`, `identity.txt` and `version.txt`. The successful identity is copied to `verified-gateway.txt`. Changes to the checked image, gateway, Compose inputs, connector or test code require a fresh Check.
- **Status** lists the separate `ecg-gateway` project. An empty list is correct after Check. The rehearsal has no local browser URL. Continue using [the original private app](https://localhost:8443/signin) for interactive work.
- An offline run needs the previously installed images, dependencies, fixture files and verified private image ID. On a new machine follow [laptop setup](LAPTOP_SETUP.md) for the engine and the full [private Docker preparation](DOCKER.md) for the remaining artifacts. The portable patient demo alone cannot provision a shared gateway.

## What the gateway verifies

```text
Invited researcher or patient
    → HTTPS and Cloudflare Access for the exact application hostname
    → locally managed named tunnel with an exact ingress rule and fallback 404
    → cloudflared in the shared Docker network namespace
    → certificate-verified NGINX on 127.0.0.1:9443 inside Docker
    → Waitress on 127.0.0.1:8080 inside Docker
    → independent Access signature check → ECG account session and role checks
```

No host port mapping, LAN listener, router forwarding, Docker socket, host network mode or temporary public URL is required. The generated origin certificate uses `localhost` as the connector's internal TLS name. The external hostname is the application Host. The connector receives the public certificate as its origin trust anchor. Only NGINX receives the private key. The hostname, connector settings, credentials and proxy credentials are generated or provisioned into isolated memory-backed volumes. The web process removes its bootstrap file. Logs and verification files are kept separate from source control. Docker administration remains privileged.

The connector enforces the Access team and application audience in its [origin settings](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/origin-parameters/). The web process independently verifies signed application JWTs against the team's [Cloudflare signing keys](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/). It checks algorithm, key ID, signature, issuer, audience, issue and expiry times, subject and application token type. The key cache lasts up to ten minutes. Refresh attempts are throttled to one per 30 seconds. Invalid or expired evidence fails closed. A valid Access token grants no application role.

NGINX accepts one hostname and HTTPS forwarding, uses the connector's [CF-Connecting-IP](https://developers.cloudflare.com/fundamentals/reference/http-headers/) for visitor limits and replaces forwarding credentials. It forwards the two ECG cookies and allowlisted request headers. Cloudflare identity headers do not select accounts. It hides health endpoints and limits request sizes, methods, encoding, concurrent requests and rates. The web layer also requires an exact Origin for POST. The two outer HTTP credentials are random, generated per start and injected by NGINX. Users sign in through Access and the normal ECG form. Owner MFA and verification rules still apply.

Offline verification covers signed test identities, denial cases, pinned TLS, NGINX syntax, connector CLI and route selection, sign-in, role permissions, synthetic model requests and reports, attribution, feedback and rate-limit recovery. These functional checks establish neither clinical accuracy nor external availability. The WSL engine warns that separate swap limits are unavailable. Verify the host memory and swap policy before admitting real traffic.

## Future activation only after the owner selects a domain

This procedure is for restricted staging with synthetic uploads. It uses the original `ecg_staging` Supabase schema and the protected Windows settings. It shares accounts, quotas, review state, training requests and mail with the private staging services. The existing health task will not start this remote gateway after a reboot. Enable access only after reviewing that scope, [production gates](PRODUCTION.md), encrypted backup recovery, account ownership, data handling, host security, monitoring, power and capacity.

1. Add a domain you control to Cloudflare. Choose an unused staging hostname. Create a [self-hosted Access application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) for that **entire hostname** before adding DNS. Allow only the approved test identities, require MFA and deny all other users. No bypass policies. Record the team slug from `<team>.cloudflareaccess.com` and the application's 64-character lowercase audience tag (AUD). Keep Access login sessions short. Enable HTTPS and WAF filtering, bypass caching for all paths and avoid body and credential logging.
2. Use a **locally managed** named tunnel following [Cloudflare's provisioning steps](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/create-local-tunnel/). The gateway generates its own locked ingress. A dashboard-managed tunnel token is a different format. Do not use a Quick Tunnel, the origin certificate from the private installation or the dashboard's default service command. On this PC the following future administrative commands use the verified binary in D's WSL distribution. The WSL root home is inside the project’s D-backed virtual disk. Use only a trusted Windows account with exclusive access to that distribution.

```powershell
$cf = '.runtime/docker/cloudflared/cloudflared-2026.12.2'
wsl.exe -d ECG-Docker-D --cd "$PWD" --exec $cf tunnel login
wsl.exe -d ECG-Docker-D --cd "$PWD" --exec $cf tunnel create ecg-research-staging
```

3. Complete authorization in the browser when prompted by login. Protect the administrative `cert.pem` separately from the tunnel credentials. Never mount that account certificate into the stack. Store the new tunnel-specific credentials JSON in an approved private vault. Its required properties are `TunnelID`, `AccountTag` and `TunnelSecret`. Avoid editor backups, clipboard history, screen sharing, transcripts and chat. No credentials belong in this guide, Vercel, the project .env or a Git repository. The connector uses only those three tunnel fields.
4. Confirm the official [tunnel network requirements](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/), including outbound connector connectivity, DNS, HTTPS to the fixed Access issuer and the app's approved database and mail endpoints. Verify that neither the Windows firewall nor the router maps any ECG ports. Re-run the local Check. Only then start the connector explicitly with real public settings. Replace every placeholder.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
$hostName = 'REPLACE_WITH_YOUR_STAGING_HOSTNAME'
$team = 'REPLACE_WITH_ACCESS_TEAM_SLUG'
$aud = 'REPLACE_WITH_APPLICATION_AUD'
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Connect -EnableTunnel -Hostname $hostName -Team $team -Audience $aud
```

5. Enter **only** the one-line tunnel credentials JSON at the hidden local prompt. Do not pass it on the command line. The launcher uses the existing user-bound DPAPI web settings, scoped database role and certificate validation. It verifies that the local origin is healthy and refuses a request missing Access credentials before starting the connector. Registration requires the connector's own loopback readiness check. A failed start rolls back this Compose project. Check logs privately and stop if the configuration differs from the approved one.
6. Confirm the connector is healthy in Cloudflare and that Access is active. Only after authorization to publish, add the named tunnel DNS route from the repository root in the same PowerShell session.

```powershell
wsl.exe -d ECG-Docker-D --cd "$PWD" --exec $cf tunnel route dns ecg-research-staging $hostName
"https://$hostName/signin"
```

7. From a second network and a fresh browser verify Access before ECG sign-in, unauthorized denial, correct TLS, no cache sharing, sign-in and logout, owner MFA, separate patient and verified researcher permissions, real visitor IP handling, upload limits and synthetic records at all three rates. Verify denial after Access expiry, rate limits, error responses, key refresh, tunnel restart and rollback. Test redirects and CSRF through the actual provider. A connector showing Healthy alone is insufficient. Keep Vercel and public rollout disabled until all external checks pass and the owner reviews them.

## Stop or roll back

Immediately deny access in Cloudflare and remove the hostname's route if one exists. Stop just this gateway and check the existing private service.

```powershell
$pw = (Resolve-Path .runtime\staging\task-pwsh\pwsh.exe).Path
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Stop
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgGateway.ps1 -Action Status
& $pw -NoProfile -File .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
```

Stop removes the separate gateway containers and ephemeral volumes. It does not remove DNS records, revoke Cloudflare credentials, restore database changes, erase staging reviews or stop the original local app. Rotate compromised credentials, revoke affected sessions, keep the hostname denied and rerun Check on the restored release before any approved reconnection. To keep the site private, leave the connector stopped.
