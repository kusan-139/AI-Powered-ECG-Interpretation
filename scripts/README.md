# Windows commands

Run commands from the project root. The laptop demo is independent of the provisioned host. All Windows installations use D. Follow the [laptop prerequisites](../docs/LAPTOP_SETUP.md) before setup.

| Goal | PowerShell command |
| --- | --- |
| Install and launch the local demo | `.\setup.ps1` |
| Start an installed demo | `.\start.ps1` |
| Inspect demo containers | `.\status.ps1` |
| Stop the demo and discard its temporary database | `.\stop.ps1` |
| Inspect the provisioned private host | `.\status.ps1 -PrivateHttps` |
| Pause or resume only private HTTPS | `.\stop.ps1 -PrivateHttps` or `.\start.ps1 -PrivateHttps` |

The demo uses [port 18092](http://127.0.0.1:18092/signin). Use `-UseVerifiedImage` with both setup and start if the verified D-drive image is already available. Private HTTPS uses PowerShell 7 and [port 8443](https://localhost:8443/signin). The short commands leave the public tunnel, Windows app, training worker and backup schedule alone. Follow the [ngrok runbook](../docs/NGROK.md) to manage public access.

## Where to find each operation

| Directory | Contents |
| --- | --- |
| [setup](setup/) | Laptop, Supabase, email, tunnel enrollment, owner access and scheduled task installation |
| [deployment](deployment/) | Windows web app, GPU worker, Docker, gateway, ngrok and session commands |
| [monitoring](monitoring/) | Service health and restart observation |
| [backup](backup/) | Encrypted staging backups and restore checks |
| [training](training/) | Resumable fusion experiment |
| [testing](testing/) | Browser, latency, release, rollback and integration checks |
| [internal](internal/) | Helpers used by other scripts |

## Existing Windows installations only

Skip this section on a clean laptop. When upgrading an older installation that registered tasks at the project root, finish any active rehearsal first. In PowerShell 7 under the provisioning user, run the following from the same D-drive checkout. The first command previews changes. The second changes only recognized task actions and leaves the running worker alone.

```powershell
.\scripts\setup\Update-EcgTaskPaths.ps1
.\scripts\setup\Update-EcgTaskPaths.ps1 -Apply
```

The gateway checks include the manager's file path and contents. Rerun the checks for each provisioned gateway after this update. These checks use isolated Docker projects. They do not enroll a tunnel.

```powershell
.\scripts\deployment\Invoke-EcgNgrok.ps1 -Action Check
.\scripts\deployment\Invoke-EcgGateway.ps1 -Action Check
.\scripts\testing\Test-EcgPrivateSuite.ps1
.\status.ps1 -PrivateHttps
```

If an action differs from the expected definition, inspect it in Task Scheduler before making changes. See [operations](../docs/OPERATIONS.md) for provisioning and [private HTTPS](../docs/PRIVATE_HTTPS.md) for recovery.
