# Phase 7D · Windows GPU worker and Docker HTTPS

Run from the project directory on D using PowerShell 7 as the Windows user who owns staging. Keep the existing CUDA overlay on Windows. The private Linux web image uses CPU inference. The Windows worker and the web service use separate restricted database roles and signing secrets. Only the Windows worker writes production-format candidate artifacts. Both private web containers read the existing `.runtime/staging/candidates` mount. The worker does not publish a network API.

## Check without taking work

```powershell
Get-PSDrive D
& .\scripts\deployment\Start-EcgStaging.ps1 -CheckWorker
Get-ScheduledTask -TaskName 'ECG Research - Private staging worker'
& .\scripts\deployment\Invoke-EcgDocker.ps1 -Action HttpsStatus
& .\scripts\monitoring\Test-EcgHealth.ps1
```

The check verifies CUDA allocation and forward/backward computation using project-local PyTorch, checks the database role, reads aggregate job and cohort counts in a read-only transaction and loads the seven reference checkpoints against their locked identities. It never claims work, acquires the training lock, writes a heartbeat or submits a job. A healthy device can coexist with insufficient training data. A sample-count preview is provisional until the worker validates source bytes, lineage, approvals and official overlap.

The existing scheduled worker starts at logon under the provisioning user. It needs the encrypted worker connection and training key, the project virtual environment and the CUDA overlay. The GPU check runs before polling. No automatic CPU fallback is enabled. For a fresh staging machine use the [operations guide](OPERATIONS.md) and `& .\scripts\setup\Install-EcgWorkerTask.ps1` once. For a stopped, already-registered task use `Start-ScheduledTask -TaskName 'ECG Research - Private staging worker'`. Check that no training is active and the previous Python worker has exited before any maintenance restart. The scheduler can keep working with the chat closed while Windows is running and the provisioning user is signed in.

If CUDA cannot create a context, leave jobs unstarted. Check `nvidia-smi`, available Windows memory and any duplicate worker instances. After competing workloads finish, rerun `& .\scripts\deployment\Start-EcgStaging.ps1 -CheckWorker` separately. A transient driver 208 allocation failure occurred during a standalone probe and cleared on retry. The cause was not established.

## Rehearse in isolation

Complete the [private HTTPS checks](PRIVATE_HTTPS.md) first. Use the verified image and the existing project-local `ECG-Docker-D` engine. The launcher checks the engine and HTTPS identities and does not decrypt live settings for this action.

```powershell
& .\scripts\deployment\Start-EcgStaging.ps1 -RehearseWorker
Get-ChildItem .runtime/docker/reports/gpu-*.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1
```

The rehearsal uses disposable PostgreSQL and HTTPS on randomly assigned loopback ports. It creates separate test roles, synthetic reviewer and owner sessions, temporary keys and a fresh test certificate. It creates 50 synthetic PTB-XL uploads per rate and 30 MIT-BIH uploads through the Flask test client and approval forms. The HTTPS client checks the temporary server certificate. A test owner requests each batch from the Docker dashboard. Each job runs in a Windows process using the worker CLI, with only test worker credentials. The web service receives the candidate directory as a read-only mount. Separate checks cover the unpromoted state, rejection of an incorrect candidate hash, explicit promotion, a prediction with the exact candidate checkpoint, and rollback. The real Supabase queue and real releases are never used.

The result JSON records synthetic provenance, GPU and runtime, signed snapshot identity, baseline and candidate hashes, patient counts, epoch selection and release checks. The test cleans up its containers, temporary configuration volumes, raw files and weights on exit. A completed run is evidence of software interoperability only. Random signals and constructed labels cannot show improved accuracy.

## Verified run on 19 December 2026

The final [local evidence file](../.runtime/docker/reports/gpu-ffc99e8531bf0f9d.json) contains seven distinct candidate identities. All seven completed GPU fitting, owner review, prediction through Docker HTTPS, and rollback in a disposable database. Every job trained with seed 42, FP32 and two batches of ten on the NVIDIA GeForce RTX 5060. The following figures are peak PyTorch allocations for these small synthetic training runs. Allow for additional driver and process memory.

| Waveform architecture | 100 Hz | 500 Hz |
| --- | ---: | ---: |
| CNN + Transformer | 69.77 MiB | 71.73 MiB |
| ResNet1D | 69.49 MiB | 71.46 MiB |
| CNN + BiLSTM | 89.07 MiB | 91.03 MiB |

The separate 360 Hz MIT-BIH task peaked at 67.68 MiB. The earlier in-process test also passed. A subsequent attempt with CUDA loaded in both the test driver and the worker failed with an accelerator error. The finished rehearsal runs only the fixture driver on CPU and verifies training on CUDA in separate worker processes. These measurements do not predict full-dataset training requirements.

## Real feedback workflow

Open [Training runs](https://localhost:8443/admin#training) with the verified owner account. Review the counts for each dataset and rate before requesting a batch. PTB-XL needs at least 10 training, 5 selection, 5 calibration, 20 threshold and 10 test patients per rate. MIT-BIH needs 10, 5, 5 and 10 respectively without a threshold partition. Class coverage, verified grouping, consent and source integrity must also pass. PTB-XL needs at least ten patients per outcome for each label in the threshold partition. Partially reviewed PTB-XL rows are only usable in training.

The feedback protocol fine-tunes seed 42 waveform-only baselines for two epochs. The metadata-enabled prediction defaults remain separate. A completed run requires an owner decision. Inspect both test reports before promotion. PTB-XL releases are explicit research selections and MIT-BIH releases use the matching baseline. Use **Restore frozen baseline** to roll back. The worker does not promote candidates.

New worker reports include observed forward-pass batch sizes, training-batch count, device, input dtype, determinism, accumulation, PyTorch and CUDA versions, and peak PyTorch allocated memory during fitting. A CUDA memory failure marks a job failed with a retry message. Free GPU memory before a dashboard retry. Monitor disk space independently. Keep the existing 5 GiB warning enabled and allow extra space for snapshots and checkpoints. No dataset or checkpoint cleanup is automatic.
