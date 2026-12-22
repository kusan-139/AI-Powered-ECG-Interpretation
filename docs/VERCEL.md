# Getting a link for ECG Research with Vercel

**For the current Phase 8B deployment**, use [the Docker and ngrok setup guide](NGROK.md#5-connect-vercel). [Vercel Drop](https://vercel.com/docs/drop) accepts the generated single-page folder. No GitHub account or Vercel API token is needed for that route. Send [the visitor guide](VISITOR.md) to invited testers.

**For the free ngrok route without a purchased domain**, use the [Phase 8B guide](NGROK.md). It generates the Vercel file with a link to the assigned HTTPS domain's `/open` path. The generic redirect examples below point to a different deployment. No public site has been created by the offline checks.

**For this repository's Phase 8A gateway**, follow the [local check and named tunnel runbook](GATEWAY.md) before any remote deployment. It uses a locally managed tunnel and a dedicated NGINX listener inside Docker. Use that procedure in place of the generic host networking or dashboard-managed connector examples below. The current rehearsal is offline. It produces no public application URL.

Start with [the laptop guide](LAPTOP_SETUP.md). Decide who needs to open the app. **Docker does not issue a public website address.** Vercel gives a URL to what you deploy there. This repository serves HTML, sessions, uploads, predictions, reviews and the dashboard from Flask. Keeping them together on one application origin lets the existing login and CSRF checks work.

| You want | Address to use | What must be running |
|---|---|---|
| Test on the same laptop | [Demo](http://127.0.0.1:18092/signin) or the original PC's [private HTTPS](https://localhost:8443/signin) | The corresponding local service |
| Give students a page to open **their own installed demo** | Vercel static page pointing to `http://127.0.0.1:18092/signin` | Each student runs the demo on their own computer |
| Give invited researchers one shared app | An approved HTTPS host such as `https://research.example.org/signin` | A dedicated hosted service and protected gateway |
| Offer a short Vercel link to that shared app | A Vercel production address such as `https://ecg-research-link.vercel.app` | A Vercel page or redirect plus the hosted service above |

All `example.org` names and Vercel project names here are placeholders. Replace them with addresses you own and verify. No domain or deployment is created by the laptop installer.

## Option 1. A working Vercel page for a local class demo

1. Start the [local demo](LAPTOP_SETUP.md#first-login). Check its address in a fresh browser profile.
2. Use the isolated [one-file page](../vercel-link/index.html). Copy only this file into a new folder on D. From the project root run the following once. The code stops if the destination already exists.

```powershell
$site = 'D:\ecg-vercel-site'
if (Test-Path $site) { throw 'Choose an unused folder.' }
New-Item -ItemType Directory -Path $site | Out-Null
Copy-Item -LiteralPath .\vercel-link\index.html -Destination $site
Set-Location $site
Get-ChildItem -Force
```

3. Open `D:\ecg-vercel-site\index.html` in a text editor. Change the link `https://research.example.org/signin` to `http://127.0.0.1:18092/signin`. Change the button text to **Open my installed demo**. Tell visitors to run the local installer first. Keep the local address visible in the instructions. Use only the generated demo password on this device.
4. Save, open the HTML file in your browser and click the button. You should reach the local sign-in form. If the browser blocks navigation to a local HTTP address, open the address directly. Leave browser security settings enabled.
5. Proceed to [publish the page](#publish). The page is a shortcut. A phone and a laptop have different loopback addresses. For a phone to use the laptop’s models without installing anything, choose Option 2.

## Option 2. A shared, remotely accessible application

**Recommended layout**

```text
Browser → Vercel landing page → user opens https://research.your-domain/signin
                             → protected edge → private gateway → Flask + Waitress
                                                              → private PostgreSQL
```

Once the browser opens the application, its sign-in, uploads and model responses stay on that application hostname. Vercel only serves the landing page. You can share the application URL directly and omit Vercel.

### A. Obtain a real application address

1. Pick a domain you control and a staging subdomain such as `research-staging.example.org`. Choose a managed HTTPS edge that supports authenticated origin connections, request filtering and access restrictions. Choose a dedicated, always-on Linux x86-64 server for the backend, or an independently isolated computer under your control. A laptop must stay powered, awake, connected and supervised. Hosting, a domain, traffic and edge features may incur charges.
2. Keep the existing private deployments isolated. The local NGINX instance fixes the host to localhost. The private Docker launcher rejects a public origin in `api/serve.py`. **Do not publish, port-forward or tunnel directly to 8091, 8092, 8443, 18092, PostgreSQL or Docker's socket.** The disposable patient login is for local demonstrations only.
3. Prepare a separate hosted staging environment using the full source and authorized model bundle. Follow [fresh database provisioning](OPERATIONS.md#fresh-installation-in-a-dedicated-database) in a restricted administrative session. Create the web and worker logins, run the owner enrollment process with MFA and configure real SMTP where required. Test with synthetic accounts. Keep the database outside the public Data API. No private database operation belongs in a Vercel build.
4. From [service.env.example](service.env.example) supply just the **web** settings through the host secret manager. Set `ECG_PUBLIC_ORIGIN=https://research-staging.example.org` with no path or trailing slash. Set `ECG_REQUIRED_MODELS=ptbxl,mitbih`, a dedicated `ECG_USERNAME` and random `ECG_PASSWORD` of at least 16 characters for the outer HTTP authentication, an independent 64-character lowercase hex `ECG_PROXY_SECRET`, the restricted `ECG_SUPABASE_DB_URL` with CA validation, `ECG_RECEIPT_SECRET`, `ECG_OWNER_TOTP_SECRET` and an absolute writable private `ECG_EVENT_DIR`. Match the approved `ECG_DB_SCHEMA`. Supply SMTP variables for registration and recovery. Leave `ECG_ALLOWED_ORIGINS` unset for same-origin operation. Keep worker, migration, training and privileged database credentials out of the web process. Users may see the outer authentication challenge before application sign-in.
5. Use the hosted Waitress entry point `python -m api.serve --port 8080` behind the trusted gateway. When running natively, configure `ECG_WORKFLOW_DIR`, `ECG_STUDY_DIR`, `ECG_PTBXL_CHECKPOINT` and `ECG_MITBIH_CHECKPOINT` with absolute paths corresponding to the four mounts in [compose.yaml](../compose.yaml). When using the image on a dedicated Linux host, see the staging example below. Run the [GPU training worker](GPU_WORKER.md) separately only if needed.
6. Install and configure NGINX using [the edge template](edge.nginx.example) and [production checklist](PRODUCTION.md). Replace example hostnames, trust ranges, certificate paths and the private proxy-secret include. Permit only the managed edge to reach the gateway. Configure per-site authenticated TLS to the origin, a verified visitor-IP header overwritten by the edge, HTTPS, forwarding-header replacement, request limits, WAF rules and cache bypass. Run `nginx -t` before reloading. Never publish a rendered configuration containing secrets. See [authenticated origin pulls](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/).
7. In the domain provider's DNS or edge dashboard, create the application hostname pointing to the protected origin using the provider's assigned record type and target. Enable proxying and TLS. Wait for the certificate to be active. Do not assign the same DNS name to Vercel and the backend. If the host is behind home NAT, see the tunnel alternative below.
8. From another network, open `https://research-staging.example.org/signin` with the actual staging name. Verify the certificate, access challenge, login, logout, role boundaries, SMTP, synthetic uploads, blocked direct origin access and recovery gates in [production checks](PRODUCTION.md). Repeat on the approved final domain after changing the public origin, proxy, TLS and DNS together. **The final working sign-in address is your application link.** Copy it from the browser address bar without query parameters or session information.

### B. Using the Docker image for a separate Linux staging host

This is an infrastructure example for a dedicated host. It has not been tested on a public domain. It uses the hosted entry point, a separate database and the same image build as the demo. It never uses the disposable database script. Linux [host networking](https://docs.docker.com/engine/network/drivers/host/) shares the host network namespace, so restrict host processes, firewall and egress. Use an isolated server. Only the same-host gateway should reach Waitress on loopback.

1. Install Docker on the server and transfer the approved release using a private channel. Work from the project root. Check port 8080 is free. Prepare a restricted web-only service environment file at `/etc/ecg/web.env` via the secret manager, readable only by the Docker administrator. Use `KEY=value` lines without shell quoting. For this example set `ECG_EVENT_DIR=/events` in the file. Keep the image’s existing four model variables. If PostgreSQL needs a separate root CA, mount the actual CA certificate read-only and set the URI's `sslrootcert` to its path **inside** the container. Protect Docker administrator access because it can inspect process settings.
2. Build and start in **isolated staging only**, with the gateway closed to external traffic. The image defaults to user 10001. The event folder must be private and writable by that UID. Do not add a `-p` port mapping.

```sh
sudo install -d -o 10001 -g 10001 -m 0700 /var/lib/ecg/staging-events
sudo docker build -t ecg-research:hosted-staging .
sudo docker run -d --name ecg-hosted-staging --network host \
  --env-file /etc/ecg/web.env --read-only --init --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 128 \
  --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777 \
  --mount type=bind,src=/var/lib/ecg/staging-events,dst=/events \
  --mount "type=bind,src=$PWD/runs/ptbxl/workflow-v1,dst=/app/runs/ptbxl/workflow-v1,readonly" \
  --mount "type=bind,src=$PWD/runs/ptbxl/paired-v1,dst=/app/runs/ptbxl/paired-v1,readonly" \
  --mount "type=bind,src=$PWD/runs/ptbxl/benchmark-v1,dst=/app/runs/ptbxl/benchmark-v1,readonly" \
  --mount "type=bind,src=$PWD/runs/mitbih/benchmark-v1,dst=/app/runs/mitbih/benchmark-v1,readonly" \
  ecg-research:hosted-staging python -m api.serve --port 8080
```

3. After model initialization, run `curl --fail http://127.0.0.1:8080/api/ready` locally. Expect `ready`. A request to `http://127.0.0.1:8080/signin` without the gateway credentials must fail. Verify the listener with `ss -ltn`. Stop with `sudo docker stop ecg-hosted-staging` if anything is wrong. Record the image ID, use supervised startup, configure memory, log and CPU limits, test backups and complete section A before providing access. Retain the previous verified image for rollback. A working loopback probe alone proves no external security controls.

### C. Alternative for a laptop behind NAT

A [named Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/) can provide a stable application hostname without a router port forward. This requires a separate hosted staging configuration. The current private gateway cannot be used unchanged.

1. Add the domain to Cloudflare and complete DNS ownership and nameserver setup. First create a [self-hosted Access application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) for the intended hostname. Allow specific authorized identities and require MFA. Verify the default denial policy.
2. In the Cloudflare dashboard open **Networking → Tunnels**, create a named tunnel, select the connector OS, and follow the dashboard's installation command on the dedicated origin host. Protect the connector token as a secret. Check the connector reports healthy.
3. Before adding a route, configure a **dedicated gateway** that accepts only the authenticated connector, validates the application identity, verifies the trusted client IP, replaces inbound proxy headers, sets the app's private proxy secret and enforces the same limits and authentication as section A. A connector's source IP and certificate are different from direct edge ingress. The supplied direct-edge mTLS template requires a separately tested adaptation for this topology. If the gateway is unavailable, keep the tunnel unpublished.
4. In **Routes → Add route → Published application**, set the subdomain and domain. Route to the gateway's certificate-verified HTTPS service with its actual origin hostname. Keep TLS verification on. Verify the [published route and DNS](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/). Repeat all section A checks with Access both denied and allowed. The stable address is `https://<your-published-hostname>/signin`. A tunnel token, connector ID or local service URL is never a link to share.

### D. Put the application link on the page

Use the folder-copy commands in Option 1. Edit `index.html` and replace `https://research.example.org/signin` with the verified hosted sign-in URL from section A or C. Open the local HTML file and test **Open workspace**. Check the browser switches to the expected application hostname. Do not enter a password on the landing page.

<a id="publish"></a>
## Publish the page and get the Vercel link

### Method 1. Vercel dashboard with GitHub

1. Create a new, separate GitHub repository for the link page. Upload **only** `index.html` from `D:\ecg-vercel-site` to its root. Review it before committing. Avoid importing the ECG repository or its parent directory. The main project may include restricted research artifacts.
2. Sign in at [Vercel](https://vercel.com/new), choose the correct team, connect GitHub, grant access to the link repository and select **Import**. See [Vercel project setup](https://vercel.com/docs/getting-started-with-vercel/import).
3. Set a project name, for example `ecg-research-link`. Choose **Other** for the framework and the repository root for the root directory. Leave install and build commands empty and serve the static files at the root. No environment variables, API keys, Flask configuration, Dockerfile or backend credentials belong here. See [build settings](https://vercel.com/docs/builds/configure-a-build).
4. Click **Deploy**. When the deployment shows **Ready**, click **Visit**. Check the button. Go to the project’s **Settings → Domains** and copy the production domain including `https://`. Prefer the stable production alias over an individual build or branch preview. Vercel assigns [generated deployment URLs](https://vercel.com/docs/deployments/generated-urls). Your actual domain may contain a suffix.
5. Optional custom address such as `www.example.org` — add it in [Domains](https://vercel.com/docs/domains/working-with-domains/add-a-domain), enter the DNS records Vercel displays at your DNS provider, wait for verification and HTTPS, then test again. Leave `research.example.org` pointing to the application gateway. Vercel access restrictions cover just the landing page. Protect the application independently.

### Method 2. Vercel CLI

For users with a current authenticated [Vercel CLI](https://vercel.com/docs/cli/deploy) already installed, run these commands **only in the isolated link directory**. Use Method 1 to avoid local CLI installations or profile caches.

```powershell
Set-Location D:\ecg-vercel-site
Get-ChildItem -Force
vercel login
vercel deploy --prod
```

Select your team. For the first deployment create a new project, accept the current directory and select static files. For updates check the linked project before deploying. The CLI prints a deployment URL. Copy the stable production domain from the dashboard as above. The first deployment can be production even without `--prod`. Treat the files as public from the outset.

### Optional direct redirect

Once a **hosted** application URL works, you can skip the button. Place a file named `vercel.json` next to `index.html` in the isolated site, with your real HTTPS origin substituted below. Commit that file to the link repository or redeploy from that same isolated folder. See [Vercel redirects](https://vercel.com/docs/redirects).

```json
{
  "redirects": [
    { "source": "/", "destination": "https://research.example.org/signin", "permanent": false }
  ]
}
```

This temporary redirect changes the visible domain. Use it for ordinary link navigation only. Never send sensitive parameters or forms to the landing page. Do not redirect uploads, route `/api/*` through Vercel or place credentials in URLs. A [rewrite](https://vercel.com/docs/rewrites) that keeps the Vercel address visible would require a separately engineered and verified gateway for host validation, cookies, CSRF, trusted IPs and upload limits. A [Flask deployment on Vercel](https://vercel.com/docs/frameworks/backend/flask) uses a different runtime and does not start this Docker Compose stack.

## Final checks and rollback

- From a private browser open the **production Vercel domain**. The landing page should load without requesting secrets. For a hosted link, repeat on a phone on cellular data. Confirm access is denied before authorization and that the address bar shows the verified application hostname before sign-in.
- A page appearing while the backend is asleep proves only that Vercel works. Check the application URL directly. A 404 at Vercel usually calls for checking the root directory and `index.html`. For a gateway 502 check the origin service, certificate, connector and routing. For login loops or 403 check exact origin, hostname, TLS, gateway headers, browser cookies and the outer challenge. Keep CSRF and certificate checks enabled.
- To undo a bad link, restore the previous page or remove the redirect and redeploy. To stop remote access, deny requests at the edge and disable the published route. Removing the Vercel link alone leaves the application hostname reachable. Use the [release rollback plan](PRODUCTION.md) for backend changes.
