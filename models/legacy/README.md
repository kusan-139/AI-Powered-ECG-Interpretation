# Legacy research artifacts

These files are historical evidence. The application does not load them. Use [the remediation checklist](../../REMEDIATION.md) for the evaluation history and evidence.

| Artifact set | Historical accuracy | Historical macro F1 | Evaluation limitations |
| --- | ---: | ---: | --- |
| MIT-BIH | 99.25% | 0.957 | Beat-wise split shared all 47 subjects across partitions and contained overlapping copies of source waveforms. |
| PTB-XL | 70.36% | 0.607 | The experiment used alphabetical single-label targets and a local patient split that assigned official fold-10 examples to training. |

`SHA256SUMS.txt` records the original file contents before archiving. The training history and report for each run belong to the corresponding historical checkpoint. Do not reuse these files for a corrected benchmark.
