![AI-Powered ECG Interpretation. Synthetic lead II waveform at 500 Hz.](docs/assets/ecg-header.svg)

<p align="center">
  <strong>Kusan Chakraborty</strong> &nbsp; <a href="https://github.com/kusan-139">@kusan-139</a>
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="#upload-a-sample-ecg">Sample ECGs</a> &nbsp; · &nbsp;
  <a href="#ptb-xl-benchmarks">Benchmarks</a> &nbsp; · &nbsp;
  <a href="#download-all-datasets">Datasets</a> &nbsp; · &nbsp;
  <a href="#documentation">Documentation</a> &nbsp; · &nbsp;
  <a href="#licensing">Licensing</a>
</p>

Compare three neural networks on the **same 12-lead ECG**, explore which parts of a waveform influenced a score, or classify a single heartbeat. Use the benchmark page to check the evaluation report for the model you selected.

> [!IMPORTANT]
> **Research and education only.** Use synthetic recordings for the demo. Predictions and attribution maps are unsuitable for diagnosis, triage, or treatment decisions.

## Quick start

**Have an invitation?** Follow the [visitor guide](docs/VISITOR.md) to sign in from your browser. You can skip installation.

**Running locally?** Start with the [Windows prerequisites](docs/LAPTOP_SETUP.md). You’ll need x64 Windows, WSL 2, Git, and space on D. The repository includes the trained models and sample ECGs. You can try the demo without downloading the training datasets or using a GPU.

Run in PowerShell from a folder on D.

```powershell
$repo = 'https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git'
git clone --no-tags --depth 1 $repo
Set-Location AI-Powered-ECG-Interpretation
.\setup.ps1
```

When the terminal prints **Windows loopback check passed**, open [the local dashboard](http://127.0.0.1:18092/signin) and sign in with the temporary Patient credentials from setup.

| First launch | Later launches | Check containers | End the session |
| --- | --- | --- | --- |
| `.\setup.ps1` | `.\start.ps1` | `.\status.ps1` | `.\stop.ps1` |

Stopping the demo discards its temporary database. For a provisioned private host, use `.\status.ps1 -PrivateHttps` in PowerShell 7. See the [script guide](scripts/README.md) for service controls and scheduled task upgrades.

## Upload a sample ECG

Use a synthetic ECG to test the prediction page. Start with the **100 Hz PTB-XL** CSV below or find it in `examples/synthetic-ecg/`. Choose PTB-XL, select **100 Hz** and **CNN + Transformer**, upload the CSV in **mV**, and choose **Analyze ECG**. Switch to ResNet1D at the same rate to compare predictions without uploading again.

| Synthetic file | Input | Prediction |
| --- | --- | --- |
| [PTB-XL · 100 Hz](examples/synthetic-ecg/synthetic-ptbxl-100hz.csv) | 12 leads × 1,000 samples | Five independent labels for a 10-second ECG |
| [PTB-XL · 500 Hz](examples/synthetic-ecg/synthetic-ptbxl-500hz.csv) | 12 leads × 5,000 samples | The same five labels at the higher native rate |
| [MIT-BIH · 360 Hz](examples/synthetic-ecg/synthetic-mitbih-360hz.csv) | MLII and V1 × 200 samples | One class for a presegmented beat |

The browser accepts named-lead CSV and [ECG Research XML](docs/REFERENCE.md#ecg-research-xml). Match the native rate to the file. A 360 Hz beat belongs on the MIT-BIH page.

### What you can explore

- **Patient view** gives a plain-language summary. Verified **Researcher / Doctor** accounts can inspect scores, thresholds, decisions, and exports.
- **Waveform attribution** shows how lead and time regions influence a selected model score. [Integrated Gradients and Grad-CAM checks](docs/MODEL_CARD.md#attribution-checks) explain when overlays are available and what they measure.
- **Reviewed feedback** starts with an explicit save of the ECG and the selected prediction. The owner reviews proposed labels before eligible records can enter a training batch. [Candidate evaluation and deployment](docs/OPERATIONS.md#feedback-training-and-deployment) require separate decisions.

## PTB-XL benchmarks

Each row links to a saved report for **2,121 ECGs from 1,843 patients** on official fold 10. The seven checkpoints used seed 42 and two training epochs. Folds 1–8 supplied training data. Separate patient groups on fold 9 supported model selection, calibration, and threshold fitting.

| Model and report | Rate | Patient context | Per-label accuracy | Exact match |
| --- | ---: | --- | ---: | ---: |
| [CNN + Transformer](runs/ptbxl/workflow-v1/transformer-100-weight-42/report.json) | 100 Hz | Age, recorded sex, weight | 85.38% | 53.14% |
| [CNN + Transformer](runs/ptbxl/workflow-v1/transformer-500-waveform-42/report.json) | 500 Hz | None | 86.12% | 56.01% |
| [CNN + BiLSTM](runs/ptbxl/workflow-v1/bilstm-100-waveform-42/report.json) | 100 Hz | None | 80.33% | 44.98% |
| [CNN + BiLSTM](runs/ptbxl/workflow-v1/bilstm-500-waveform-42/report.json) | 500 Hz | None | 75.28% | 38.71% |
| [CNN + BiLSTM (opt-in)](runs/ptbxl/workflow-v1/bilstm-500-weight-42/report.json) | 500 Hz | Age, recorded sex, weight | 79.25% | 43.94% |
| [ResNet1D](runs/ptbxl/workflow-v1/resnet1d-100-waveform-42/report.json) | 100 Hz | None | 86.87% | 57.47% |
| [ResNet1D](runs/ptbxl/workflow-v1/resnet1d-500-both-42/report.json) | 500 Hz | Age, recorded sex, height, weight | 86.37% | 56.62% |

**Per-label accuracy** counts the correct yes/no decisions across all five labels. **Exact match** requires all five decisions to agree with the reference on the same ECG. For example, ResNet1D at 100 Hz got 86.87% of label decisions right and matched every label on 57.47% of recordings.

The 500 Hz BiLSTM defaults to ECG alone. Its context variant requires explicit research access. Context-enabled checkpoints encode missing values, including blank height and weight for ResNet1D at 500 Hz.

> [!NOTE]
> These configurations were chosen after earlier fold-10 results were available. The table describes this reused cohort. Comparing rows with different models or inputs cannot isolate the effect of sampling rate or patient context. See the [study design and limitations](docs/MODEL_CARD.md#selected-prediction-workflow) and [frozen checkpoint identities](runs/ptbxl/workflow-v1/lock-with-optional.json).

## Download all datasets

The demo already includes trained models and synthetic ECGs. For training or data analysis, use Git and Python 3.10 or newer to download **PTB-XL and MIT-BIH** in all 15 batches.

**New checkout · one PowerShell command**

Run this line from a parent folder on D with at least 6 GiB free. It creates a new `AI-Powered-ECG-Interpretation` folder, then downloads and verifies the datasets. Allow additional space for Docker and training.

```powershell
git clone --no-tags --depth 1 --single-branch --branch main https://github.com/kusan-139/AI-Powered-ECG-Interpretation.git AI-Powered-ECG-Interpretation; if ($LASTEXITCODE -eq 0) { Set-Location AI-Powered-ECG-Interpretation; python -B tools/fetch_ecg_data.py }
```

**Already cloned the project or resuming an interrupted download?** Run this from the project root.

```powershell
python -B tools/fetch_ecg_data.py
```

The downloader checks each file and skips matches. Batches 1–14 restore the source recordings under `data/`, and batch 15 adds prepared manifests under `prepared/` and historical arrays. Use `--raw-only` to skip batch 15 or `--verify-only` to check existing files offline. See the [manual batch instructions and macOS/Linux command](docs/DOWNLOAD.md) and [dataset licenses](data/NOTICES.md).

## Documentation

### Get started

| Goal | Guides |
| --- | --- |
| Use a hosted demo | [Visitor sign-in and sample uploads](docs/VISITOR.md) |
| Run the app locally | [Laptop installation](docs/LAPTOP_SETUP.md) · [PowerShell commands](scripts/README.md) · [Docker setup](docs/DOCKER.md) |
| Prepare the data | [Downloads and checksums](docs/DOWNLOAD.md) · [Dataset sources and licenses](data/NOTICES.md) |
| Integrate the prediction API | [Technical reference](docs/REFERENCE.md) · [Waveform contract](docs/REFERENCE.md#waveform-input-contract) · [API examples](docs/REFERENCE.md#research-upload-api) |

### Research and evaluation

| Goal | Guides |
| --- | --- |
| Train the selected models | [GPU preflight](docs/REFERENCE.md#check-the-gpu) · [Training and release commands](docs/REFERENCE.md#train-and-publish) · [Artifact schemas](docs/SCHEMAS.md) |
| Understand the benchmarks | [Model cards](docs/MODEL_CARD.md) · [Paired study](docs/REFERENCE.md#paired-ptb-xl-study) · [Subgroup and generalization report](docs/GENERALIZATION.md) |
| Compare patient metadata variants | [Accuracy with and without metadata](runs/ptbxl/fusion-v2/RESULTS.md) |
| Review labels and evaluate a candidate | [Eligibility and minimum support](docs/REFERENCE.md#review-and-retraining) · [GPU worker](docs/GPU_WORKER.md) |

### Deployment and maintenance

| Goal | Guides |
| --- | --- |
| Manage the private installation | [Accounts, email and backups](docs/OPERATIONS.md) · [Private HTTPS](docs/PRIVATE_HTTPS.md) · [Monitoring and recovery](docs/PRIVATE_CONTINUITY.md) |
| Share a demonstration | [Vercel landing page](docs/VERCEL.md) · [ngrok](docs/NGROK.md) · [Cloudflare Tunnel](docs/GATEWAY.md) |
| Prepare a release | [Deployment](docs/DEPLOYMENT.md) · [Capacity tests](docs/CAPACITY.md) · [Private release checks](docs/PRIVATE_RELEASE.md) · [Production and rollback](docs/PRODUCTION.md) |

<details>
<summary><strong>Project history and archived experiments</strong></summary>

- [Original implementation brief](docs/MASTER_IMPLEMENTATION_PROMPT.md)
- [Remediation checklist](REMEDIATION.md) and [delivery summary](docs/DELIVERY.md)
- [Research verification record](RESEARCH_CHECKLIST.md)
- [Legacy model artifacts](models/legacy/README.md)

</details>

## Licensing

**Software and documentation** · Copyright © 2025 Kusan Chakraborty. The [MIT License](https://github.com/kusan-139/AI-Powered-ECG-Interpretation/blob/main/LICENSE) allows you to use, modify, distribute, and sell the software. Include the copyright and permission notices in copies or substantial portions of the software. The software comes without warranty.

**ECG datasets** · Each PhysioNet release has its own attribution requirements.

| Dataset | License |
| --- | --- |
| [PTB-XL 1.0.3](https://physionet.org/content/ptb-xl/1.0.3/) | [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/) |
| [MIT-BIH Arrhythmia Database 1.0.0](https://physionet.org/content/mitdb/1.0.0/) | [Open Data Commons Attribution License 1.0](https://opendatacommons.org/licenses/by/1-0/) |

See the [dataset notices](data/NOTICES.md) for author credits, citations, and redistribution details.

---

<p align="center">
  <strong>Created by Kusan Chakraborty</strong><br>
  <a href="https://github.com/kusan-139">@kusan-139</a> &nbsp; · &nbsp; <a href="#quick-start">Back to quick start</a>
</p>
