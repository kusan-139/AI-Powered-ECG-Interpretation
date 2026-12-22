# Download AI-Powered-ECG-Interpretation

Use this guide for the [public GitHub project](https://github.com/kusan-139/AI-Powered-ECG-Interpretation). The application runs locally after setup. People visiting an existing demonstration need only the [visitor guide](VISITOR.md).

Already have a checkout from before the rename? Run this from the checkout root to update its remote, then pull the latest downloader. Your existing datasets stay in place.

```powershell
git remote set-url origin https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git
git pull --ff-only origin main
```

## 1. Requirements

- Use a new folder with at least 6 GiB free for the checkout and downloads. Training, Python packages, backups and Docker need additional space. Choose a short path on D, such as `D:\projects`.
- Install [Git](https://git-scm.com/downloads) and [Python](https://www.python.org/downloads/). Verify `git --version` and `python --version`. The downloader uses Python 3.10+ and the standard library. If your interpreter is named `py` or `python3`, substitute that command. The application has separate runtime requirements in the [runtime instructions](REFERENCE.md#run-the-dashboard-on-windows).
- No GitHub token, Git LFS, Supabase login, GPU or Docker daemon is needed for these downloads. Do not copy anyone else's host configuration.

## 2. One command in PowerShell

From the chosen parent folder run the following. Use a fresh destination called `AI-Powered-ECG-Interpretation`.

```powershell
git clone --no-tags --depth 1 --single-branch --branch main https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git AI-Powered-ECG-Interpretation; if ($LASTEXITCODE -eq 0) { Set-Location AI-Powered-ECG-Interpretation; python -B tools/fetch_ecg_data.py }
```

On macOS or Linux use the following from the destination's parent.

```sh
git clone --no-tags --depth 1 --single-branch --branch main https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git AI-Powered-ECG-Interpretation && cd AI-Powered-ECG-Interpretation && python3 -B tools/fetch_ecg_data.py
```

Already downloaded `main`? Run only `python -B tools/fetch_ecg_data.py` from the project root. The same command resumes an interrupted transfer. A normal source download of `main` alone includes the code, models, reports, synthetic examples and checksum lists. The large datasets live in separate Git tags to keep the default checkout small.

## 3. Manual installation by batch

1. Clone just `main` and enter the checkout.

```powershell
git clone --no-tags --depth 1 --single-branch --branch main https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git AI-Powered-ECG-Interpretation
Set-Location AI-Powered-ECG-Interpretation
```

2. Download the batches in order. You can stop between commands and resume at any number. These operations all target the same project directory.

```powershell
python -B tools/fetch_ecg_data.py --batch 1
python -B tools/fetch_ecg_data.py --batch 2
python -B tools/fetch_ecg_data.py --batch 3
4..14 | ForEach-Object { python -B tools/fetch_ecg_data.py --batch $_; if ($LASTEXITCODE) { throw "Batch $_ failed" } }
python -B tools/fetch_ecg_data.py --batch 15
```

| Batch | Git tag | Contents |
| --- | --- | --- |
| 1 | `ecg-data-v1-01` | MIT-BIH 1.0.0, PTB-XL 1.0.3 metadata, license and checksums |
| 2–3 | `ecg-data-v1-02` through `03` | Native PTB-XL 100 Hz files in two directory groups |
| 4–14 | `ecg-data-v1-04` through `14` | Native PTB-XL 500 Hz files, two record directories per batch |
| 15 | `ecg-derived-v1` and [the derived-file release](https://github.com/kusan-139/AI-Powered-ECG-Interpretation/releases/tag/ecg-derived-v1) | Prepared training manifests and two historical MIT-BIH arrays |

Use `python -B tools/fetch_ecg_data.py --raw-only` to obtain the two original datasets without derived files. The Git tags contain individually browsable, uncompressed source files. The four files above GitHub's regular Git size limit are separate uncompressed release assets. The downloader places each asset at its original path automatically.

### Manual Git alternative without the downloader

Starting from the root of a clean `main` checkout, fetch one tag, check its ID against [batches.json](../data/batches.json), then restore only its dataset paths. The following example uses batch 1. This Git alternative replaces matching local paths, so use a new checkout. The Python route refuses to overwrite differing files.

```powershell
$manifest = Get-Content -Raw data/batches.json | ConvertFrom-Json
$batch = $manifest.raw[0]
git fetch --no-tags --depth 1 origin "refs/tags/$($batch.tag)"
if ($LASTEXITCODE -or (git rev-parse FETCH_HEAD) -ne $batch.commit) { throw 'Batch identity mismatch' }
git -c core.autocrlf=false restore --overlay --source=FETCH_HEAD --worktree -- data/
if ($LASTEXITCODE) { throw 'Could not restore batch' }
```

Repeat the block with `$manifest.raw[1]` through `$manifest.raw[13]`, using **`git restore --overlay`** for each successive batch to retain earlier files. For the derived tag use `$batch = $manifest.derived`, repeat the fetch and ID check, then run `git -c core.autocrlf=false restore --overlay --source=FETCH_HEAD --worktree -- data/ prepared/`. Keep the checkout on `main`. Do not switch branches to a data tag.

You can also browse the [GitHub tags](https://github.com/kusan-139/AI-Powered-ECG-Interpretation/tags). In each tag merge the files inside its `data` directory into the checkout's `data` directory. Copy the derived tag's `prepared` tree to the project root. Avoid extra enclosing tag directories. On the [release page](https://github.com/kusan-139/AI-Powered-ECG-Interpretation/releases/tag/ecg-derived-v1) download the four named assets. Each double underscore in an asset name represents a directory separator. This command displays the exact source and destination mapping.

```powershell
(Get-Content -Raw data/batches.json | ConvertFrom-Json).derived.files | Where-Object asset | Format-List asset,path,sha256
```

3. Verify before training. Run from the checkout root.

```powershell
python -B tools/fetch_ecg_data.py --verify-only
```

Expect **87,960 verified files** for a full restoration or **87,909** with `--raw-only --verify-only`. The tool verifies all listed files, including the two upstream checksum lists. It leaves extra files alone. A mismatch means you should preserve the conflicting file elsewhere, then retry. If a connection fails, restore network access and rerun the same command. No GitHub credential belongs in the download command.

## 4. Layout and next steps

```text
AI-Powered-ECG-Interpretation/
  data/
    ptbxl/        ptbxl_database.csv, scp_statements.csv, records100/, records500/
    mitbih/       original WFDB records, annotations and optional historical arrays
  prepared/       versioned manifests and split assignments
  runs/           trained checkpoints, reports and evaluation artifacts
  models/legacy/  historical evidence
  examples/       synthetic upload examples
```

For current training, use the corrected workflows in the [training guide](REFERENCE.md#train-and-publish). The legacy NumPy arrays reproduce the older beat extraction path. Keep them separate from benchmark protocol decisions. Prepared manifests cover historical and current recipes. Select the intended dataset ID and matching checkpoint contract. This download does not restore private databases, local sessions, patient uploads, reviewed feedback, secrets or development environments. Use your own configuration and [follow the setup guide](LAPTOP_SETUP.md). Retain [attribution and license notices](../data/NOTICES.md).
