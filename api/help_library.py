"""Reviewed project excerpts. No runtime file discovery or model-generated links."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Guide:
    title: str
    source: str
    path: str
    keywords: str
    answer: str
    roles: tuple = ("patient", "researcher", "owner")


RESEARCH = ("researcher",)
STAFF = ("researcher", "owner")
OWNER = ("owner",)

# Keep sources aligned with README upload contracts, docs/MODEL_CARD.md and docs/OPERATIONS.md.
GUIDES = {
    "datasets": Guide("Choosing a dataset", "Project features", "/features",
        "dataset datasets dashboard website",
        "Choose PTB-XL for a 10-second recording with 12 leads. Choose MIT-BIH for a single centered beat with MLII and V1. These tasks have different label sets and their accuracy figures cannot be compared directly."),
    "uploads": Guide("Uploading a file", "Upload requirements", "/features",
        "upload uploads uploading file files csv xml format formats supported accept accepts",
        "Select the dataset and upload one de-identified CSV or ECG Research XML file. CSV needs a header with unique lead names and one voltage unit for all leads. XML carries units for each lead. Choose the native sampling rate."),
    "ptbxl": Guide("PTB-XL recordings", "PTB-XL input contract", "/features",
        "ptb xl ptbxl leads samples rate rates 100 500 recording duration seconds",
        "PTB-XL needs a complete 10-second ECG with 12 standard leads. At 100 Hz use 1,000 samples per lead. At 500 Hz use 5,000 per lead. Include I, II, III, aVR, aVL, aVF and V1 through V6."),
    "mitbih": Guide("MIT-BIH beats", "MIT-BIH input contract", "/features",
        "mit bih mitbih beat beats mlii v1 360 presegmented",
        "MIT-BIH takes one presegmented, centered beat of 200 samples per lead at 360 Hz. Include MLII and V1. The app does not detect beats in continuous recordings. Its results describe a single beat."),
    "validation": Guide("When an upload fails", "Waveform checks", "/features",
        "rejected error errors failed fails mismatch invalid units voltage timestamps clipped quality resample resampling",
        "Check the sample count, unique lead names and voltage units. The chosen rate must agree with timestamps or embedded rate information. The app does not resample or crop uploads. Check for missing values, flat signals or clipping before trying again."),
    "models": Guide("Model selection", "Selected workflow · model card", "/#benchmarks",
        "models model cnn transformer bilstm resnet resnet1d architecture architectures default switch compare comparison",
        "PTB-XL offers CNN + Transformer, CNN + BiLSTM and ResNet1D. The Transformer is the interface default. Select the native rate first, then compare models on the same accepted recording. The default does not indicate a performance ranking."),
    "context": Guide("Optional patient context", "Input modes · model card", "/#benchmarks",
        "metadata inputs context height weight age sex fusion missing blank",
        "At 100 Hz the Transformer uses age, recorded sex and weight. At 500 Hz ResNet1D uses age, recorded sex, height and weight with flags for missing measurements. BiLSTM at 500 Hz defaults to ECG only and has a separate opt-in age, sex and weight checkpoint. Other defaults use ECG only."),
    "evaluation": Guide("Reading the benchmark", "Held-out benchmarks", "/#benchmarks",
        "benchmark benchmarks accuracy evaluation performance precision recall f1 fold folds calibration trained split validation",
        "Select the model, rate and input mode in Held-out benchmarks. PTB-XL uses folds 1–8 for training, 9 for development and 10 for evaluation. Exact match requires all five labels to agree. Per-label accuracy counts each decision separately. MIT-BIH uses a separate held-out beat task."),
    "limits": Guide("What a score means", "Research limitations · model card", "/#benchmarks",
        "limitations limitation safe reliable scores score prediction predictions results abstention abstain threshold thresholds",
        "A score describes the model output. A threshold turns a score into a decision. An abstention means the model did not issue a classification. Benchmark results apply to the evaluated cohorts. This research and education app cannot diagnose a condition or recommend care."),
    "account": Guide("Account access", "Account security", "/account",
        "signin login register registration signup account password forgot reset recover recovery email sign dashboard sessions",
        "Sign in with a verified email address or username and password. For recovery, choose Forgot password on the sign-in page and enter the emailed code there. Under Account you can change your password or sign out on all devices. Never enter a password or code in chat."),
    "privacy": Guide("Upload storage", "Research data handling", "/features",
        "storage stored store saved privacy retention retain deidentified",
        "Ordinary predictions process the uploaded file in memory. Use de-identified research exports. Do not put identifiers, waveform samples, personal results or account credentials in project help."),
    "exports": Guide("Saving a result", "Result exports", "/features",
        "export exports download print json",
        "After analysis, use Download result JSON or print the result. An export is tied to the selected result and your account view. Changing the input clears the displayed result.", ("patient","researcher")),
    "attribution": Guide("Explanation overlays", "Attribution guide", "/ptbxl.html",
        "explanation explanations attribution gradients integrated grad cam overlay",
        "For an eligible PTB-XL result, choose Explain prediction and select the target label. Integrated Gradients shows model attribution across leads and time. A highlight is not a validated waveform measurement. Unsupported checkpoints have no overlay.", RESEARCH),
    "reviews": Guide("Submitting a review", "Review workflow", "/reviews",
        "feedback reviews review corrections correction withdraw verdict unsure",
        "Select the exact prediction and choose Correct, Incorrect or Unsure. Enter any corrected labels, confirm permission to retain the de-identified source and save. Check the returned review ID under My reviews to track or withdraw it. A general verdict alone supplies no training target.", RESEARCH),
    "credentials": Guide("Credential checks", "Verification workflow", "/application",
        "verification credential credentials enrollment council researcher doctor",
        "Enter the registered name, jurisdiction, council and registration number. An official register match and independent holder confirmation are both required. Editing credentials pauses research access and starts a new check.", RESEARCH),
    "staff": Guide("Verifying a contributor", "Credential checks", "/admin/credentials",
        "verification credential credentials council researcher doctor applicant applicants",
        "Check the official register and separately confirm the credential holder. Leave ambiguous checks pending. Resolve competing claims before approval. Suspension revokes sessions and flags affected reviews for revalidation.", OWNER),
    "training": Guide("Reviewing a training batch", "Training runs", "/admin#training",
        "approve approval training train retrain retraining candidate candidates rollback promote batch batches worker queue feedback reviews review",
        "Inspect saved labels and lineage in Feedback queue. Approved data still need patient and class coverage. Under Training runs, compare the candidate with its frozen baseline and decide separately whether to promote it. Use the selected run to restore the baseline.", OWNER),
    "cohorts": Guide("Minimum patient counts", "Eligibility rules", "/admin#training",
        "minimum enough cohort cohorts blocked patients",
        "At each PTB-XL rate the patient minimums are 10 for training, 5 for selection, 5 for calibration, 20 for thresholds and 10 for testing. MIT-BIH skips threshold fitting. Class coverage and disjoint patient groups are also required.", OWNER),
}

def library(role):
    return {name:doc for name,doc in GUIDES.items() if role in doc.roles}
