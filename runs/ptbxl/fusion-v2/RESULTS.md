# PTB-XL accuracy with and without patient metadata

Official fold 10 covers 2,121 paired ECGs from 1,843 patients. The waveform controls are the original paired-v1 checkpoints. Each new fit used the same training patients, preprocessing, two-epoch budget and development roles. Seed 42 is primary. Seed 43 repeats the comparison on the same patients.

Labelwise accuracy counts correct decisions across all 10,605 binary label slots. Exact match requires the full set of five decisions to agree for one ECG. Empty predictions count in both measures. Changes use unrounded percentages. Brackets give pointwise 95% intervals in percentage points from 500 paired patient bootstrap draws. An interval spanning zero leaves the direction uncertain.

All variants use age at recording and recorded sex. All four adds height and weight with independent missingness indicators. The experimental estimates variant also fills missing measurements with patient-grouped supervised predictions. No candidate has been promoted.

## Best development configuration by architecture and rate

| Architecture | Hz | Seed | Context | Labelwise before → after | Change in pp [95% interval] | Exact before → after | Change in pp [95% interval] |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| [CNN + Transformer](transformer-100-estimated-42/report.json) | 100 | 42 | All four, estimates | 84.76% → 85.46% | +0.70 [+0.08, +1.29] | 51.67% → 53.80% | +2.12 [+0.30, +3.83] |
| [CNN + Transformer](transformer-100-estimated-43/report.json) | 100 | 43 | All four, estimates | 84.62% → 85.92% | +1.30 [+0.73, +1.87] | 51.16% → 55.49% | +4.34 [+2.70, +5.99] |
| [ResNet1D](resnet1d-100-estimated-42/report.json) | 100 | 42 | All four, estimates | 86.87% → 87.04% | +0.17 [-0.26, +0.60] | 57.47% → 58.60% | +1.13 [-0.17, +2.54] |
| [ResNet1D](resnet1d-100-estimated-43/report.json) | 100 | 43 | All four, estimates | 86.53% → 86.61% | +0.08 [-0.40, +0.52] | 56.34% → 56.95% | +0.61 [-0.87, +2.10] |
| [CNN + BiLSTM](bilstm-100-height-42/report.json) | 100 | 42 | Age + sex + height | 80.33% → 77.81% | -2.52 [-3.37, -1.63] | 44.98% → 42.48% | -2.50 [-4.08, -0.85] |
| [CNN + BiLSTM](bilstm-100-height-43/report.json) | 100 | 43 | Age + sex + height | 77.43% → 77.36% | -0.07 [-0.84, +0.69] | 40.83% → 40.88% | +0.05 [-1.30, +1.46] |
| [CNN + Transformer](transformer-500-estimated-42/report.json) | 500 | 42 | All four, estimates | 86.12% → 85.58% | -0.54 [-1.01, -0.04] | 56.01% → 54.41% | -1.60 [-3.21, -0.02] |
| [CNN + Transformer](transformer-500-estimated-43/report.json) | 500 | 43 | All four, estimates | 85.88% → 86.41% | +0.53 [+0.03, +1.05] | 55.78% → 56.25% | +0.47 [-1.09, +2.13] |
| [ResNet1D](resnet1d-500-both-42/report.json) | 500 | 42 | All four | 84.41% → 86.37% | +1.96 [+1.45, +2.47] | 49.79% → 56.62% | +6.84 [+5.19, +8.46] |
| [ResNet1D](resnet1d-500-both-43/report.json) | 500 | 43 | All four | 85.81% → 86.60% | +0.79 [+0.32, +1.24] | 54.69% → 57.24% | +2.55 [+1.13, +4.07] |
| [CNN + BiLSTM](bilstm-500-weight-42/report.json) | 500 | 42 | Age + sex + weight | 75.28% → 79.25% | +3.97 [+3.18, +4.70] | 38.71% → 43.94% | +5.23 [+3.92, +6.55] |
| [CNN + BiLSTM](bilstm-500-weight-43/report.json) | 500 | 43 | Age + sex + weight | 77.60% → 78.01% | +0.41 [-0.33, +1.08] | 40.92% → 41.02% | +0.09 [-1.21, +1.38] |

## One shared configuration across all architectures and rates

The highest pooled validation accuracy used **Age + sex + weight**.

| Architecture | Hz | Seed | Context | Labelwise before → after | Change in pp [95% interval] | Exact before → after | Change in pp [95% interval] |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| [CNN + Transformer](transformer-100-weight-42/report.json) | 100 | 42 | Age + sex + weight | 84.76% → 85.38% | +0.62 [+0.01, +1.20] | 51.67% → 53.14% | +1.46 [-0.34, +3.16] |
| [CNN + Transformer](transformer-100-weight-43/report.json) | 100 | 43 | Age + sex + weight | 84.62% → 85.90% | +1.28 [+0.72, +1.83] | 51.16% → 55.63% | +4.48 [+2.81, +6.18] |
| [ResNet1D](resnet1d-100-weight-42/report.json) | 100 | 42 | Age + sex + weight | 86.87% → 86.89% | +0.02 [-0.37, +0.45] | 57.47% → 58.23% | +0.75 [-0.61, +2.02] |
| [ResNet1D](resnet1d-100-weight-43/report.json) | 100 | 43 | Age + sex + weight | 86.53% → 87.03% | +0.50 [+0.01, +0.94] | 56.34% → 58.09% | +1.74 [+0.31, +3.16] |
| [CNN + BiLSTM](bilstm-100-weight-42/report.json) | 100 | 42 | Age + sex + weight | 80.33% → 75.93% | -4.40 [-5.21, -3.54] | 44.98% → 40.26% | -4.71 [-6.25, -3.10] |
| [CNN + BiLSTM](bilstm-100-weight-43/report.json) | 100 | 43 | Age + sex + weight | 77.43% → 76.50% | -0.92 [-1.83, -0.11] | 40.83% → 38.94% | -1.89 [-3.43, -0.35] |
| [CNN + Transformer](transformer-500-weight-42/report.json) | 500 | 42 | Age + sex + weight | 86.12% → 85.11% | -1.01 [-1.52, -0.43] | 56.01% → 52.85% | -3.16 [-4.96, -1.43] |
| [CNN + Transformer](transformer-500-weight-43/report.json) | 500 | 43 | Age + sex + weight | 85.88% → 86.05% | +0.17 [-0.34, +0.70] | 55.78% → 55.16% | -0.61 [-2.33, +1.04] |
| [ResNet1D](resnet1d-500-weight-42/report.json) | 500 | 42 | Age + sex + weight | 84.41% → 85.36% | +0.94 [+0.39, +1.41] | 49.79% → 53.56% | +3.77 [+2.11, +5.46] |
| [ResNet1D](resnet1d-500-weight-43/report.json) | 500 | 43 | Age + sex + weight | 85.81% → 85.76% | -0.05 [-0.49, +0.42] | 54.69% → 54.74% | +0.05 [-1.48, +1.48] |
| [CNN + BiLSTM](bilstm-500-weight-42/report.json) | 500 | 42 | Age + sex + weight | 75.28% → 79.25% | +3.97 [+3.18, +4.70] | 38.71% → 43.94% | +5.23 [+3.92, +6.55] |
| [CNN + BiLSTM](bilstm-500-weight-43/report.json) | 500 | 43 | Age + sex + weight | 77.60% → 78.01% | +0.41 [-0.33, +1.08] | 40.92% → 41.02% | +0.09 [-1.21, +1.38] |

## Development selection

Each value below averages per-label accuracy over both seeds on the same 708 ECGs from 628 selection patients in fold 9. Ties use exact match and then column order. Each pair uses its winning configuration for both seeds. The shared choice pools all six pairs.

| Architecture | Hz | Age + sex | Age + sex + height | Age + sex + weight | All four | All four, estimates |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CNN + Transformer | 100 | 85.678% | 85.169% | 85.565% | 85.240% | **85.819%** |
| ResNet1D | 100 | 86.525% | 86.709% | 86.695% | 86.794% | **86.808%** |
| CNN + BiLSTM | 100 | 76.088% | **78.729%** | 77.641% | 77.613% | 77.260% |
| CNN + Transformer | 500 | 85.847% | 85.862% | 85.678% | 85.932% | **86.045%** |
| ResNet1D | 500 | 86.370% | 85.410% | 85.805% | **86.850%** | 86.384% |
| CNN + BiLSTM | 500 | 78.347% | 79.082% | **80.226%** | 79.082% | 74.054% |

Fold 10 was previously examined in paired-v1. These related comparisons are exploratory, without multiple-comparison correction or external clinical validation. The two seeds share the same patients. The short matched budget does not establish model convergence.

[Protocol](protocol.json) · [Locked candidates](lock.json) · [Results](results.json) · [Per-pair CSV](pair-accuracy.csv) · [Common CSV](common-accuracy.csv)
