"""
Training script for PTB-XL models.

IMPORTANT SAFETY NOTICE:
- Models trained with this script are for EDUCATIONAL AND RESEARCH use only.
- They must NOT be used for clinical or diagnostic purposes.
- Model predictions may be wrong. For any health concerns, consult a qualified medical professional.
"""

import argparse
import json
import os
from collections import Counter

import torch
import torch.nn as nn
from torch.optim import Adam
from torch.optim.lr_scheduler import ReduceLROnPlateau

from src.data.ptbxl_preprocessing import create_dataloaders
from src.models.ptbxl_model import build_ptbxl_model
from src.training.trainer import EarlyStopping, evaluate, train_one_epoch
from src.utils.artifacts import create_historical_run_dir
from src.utils.config import PTBXLConfig
from src.utils.metrics import (
    compute_classification_metrics,
    save_classification_report,
    save_confusion_matrix,
)


def parse_args():
    parser = argparse.ArgumentParser(description="Reproduce the historical PTB-XL training protocol.")
    parser.add_argument("--data_dir", type=str, default="data/ptbxl")
    parser.add_argument("--model_arch", type=str, default="baseline", choices=["baseline", "advanced"])
    parser.add_argument("--batch_size", type=int, default=64)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--use_single_lead", action="store_true")
    parser.add_argument("--device", type=str, default="cuda")
    parser.add_argument("--out_dir", type=str, default="runs/historical/ptbxl")
    return parser.parse_args()


def main():
    args = parse_args()
    create_historical_run_dir(args.out_dir)
    print("Historical PTB-XL protocol: alphabetical single-label targets and local patient split.")

    # 1. Setup Configuration
    config = PTBXLConfig(
        data_dir=args.data_dir,
        batch_size=args.batch_size,
        lr=args.lr,
        max_epochs=args.epochs,
        model_arch=args.model_arch,
        device=args.device,
        use_single_lead=args.use_single_lead,
    )

    device = torch.device(config.device if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    # 2. Load Data
    print("Loading data and creating dataloaders...")
    train_loader, val_loader, test_loader, label_map = create_dataloaders(config)
    with open(os.path.join(args.out_dir, "historical_split.json"), "x", encoding="utf-8") as stream:
        json.dump({
            "protocol": "historical_random_patient_split",
            "seed": config.seed,
            "partitions": {
                partition: [
                    {"ecg_id": int(row["ecg_id"]), "patient_id": int(row["patient_id"])}
                    for _, row in loader.dataset.df.iloc[loader.sampler.indices].iterrows()
                ]
                for partition, loader in (("train", train_loader), ("validation", val_loader), ("test", test_loader))
            },
        }, stream)
    idx_to_label = {v: k for k, v in label_map.items()}
    
    input_channels = 1 if config.use_single_lead else 12
    num_classes = len(label_map)

    # ============================================================
    # FIX START: Calculate Class Weights for Imbalance
    # ============================================================
    print("\n--- Calculating Class Weights to fix Imbalance ---")
    
    # Get indices used for training (train_loader uses a SubsetRandomSampler)
    train_indices = train_loader.sampler.indices
    
    # Get the labels for these specific indices from the dataframe
    # We access the internal dataset object to get the dataframe
    all_train_labels = train_loader.dataset.df.iloc[train_indices]["diagnostic_superclass"].values
    
    # Count frequency of each class in training set
    counts = Counter(all_train_labels)
    print("Training Class Counts:", dict(counts))
    
    total_samples = len(train_indices)
    class_weights = []
    
    # Iterate through labels in the correct order (0, 1, 2...) based on label_map
    sorted_labels = sorted(label_map.keys(), key=lambda k: label_map[k])
    
    for label_str in sorted_labels:
        count = counts.get(label_str, 0)
        if count == 0:
            print(f"WARNING: Class {label_str} has 0 samples in training set!")
            count = 1  # Prevent division by zero
        
        # Weight Formula: Total / (Number_of_Classes * Class_Count)
        # This gives higher weight to rare classes
        weight = total_samples / (num_classes * count)
        class_weights.append(weight)
    
    # Convert to tensor and move to GPU/CPU
    class_weights_tensor = torch.tensor(class_weights, dtype=torch.float32).to(device)
    print("Computed Class Weights:", class_weights_tensor)
    print("--------------------------------------------------\n")
    # ============================================================
    # FIX END
    # ============================================================

    # 3. Build Model
    model = build_ptbxl_model(config.model_arch, input_channels, num_classes)
    model.to(device)

    # 4. Setup Loss and Optimizer
    # PASS THE WEIGHTS HERE so the Loss function knows to punish errors on rare classes more
    criterion = nn.CrossEntropyLoss(weight=class_weights_tensor)
    
    optimizer = Adam(model.parameters(), lr=config.lr)
    scheduler = ReduceLROnPlateau(optimizer, mode="min", patience=3, factor=0.5)
    early_stopper = EarlyStopping(patience=7, mode="min")

    best_val_loss = float("inf")
    best_model_path = os.path.join(args.out_dir, "ptbxl_best.pth")
    history = []

    # 5. Training Loop
    print("Starting training...")
    for epoch in range(1, config.max_epochs + 1):
        print(f"\nEpoch {epoch}/{config.max_epochs}")
        
        # Train
        train_loss = train_one_epoch(model, train_loader, criterion, optimizer, device)
        
        # Validate
        val_loss, val_preds, val_targets = evaluate(model, val_loader, criterion, device)

        # Metrics
        metrics = compute_classification_metrics(
            val_targets.numpy(), val_preds.numpy(), labels=list(idx_to_label.values())
        )
        print(f"Train Loss: {train_loss:.4f} | Val Loss: {val_loss:.4f} | Val F1: {metrics['f1']:.4f}")

        # Scheduler Step
        scheduler.step(val_loss)
        
        history.append(
            {
                "epoch": epoch,
                "train_loss": train_loss,
                "val_loss": val_loss,
                "val_f1": metrics["f1"],
                "val_acc": metrics["accuracy"]
            }
        )

        # Save Best Model
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            torch.save(
                {
                    "model_state_dict": model.state_dict(),
                    "protocol": "historical-ptbxl",
                    "label_map": label_map,
                    "config": config.__dict__,
                },
                best_model_path,
            )
            print(f"Saved best model to {best_model_path}")

        # Early Stopping
        if early_stopper.step(val_loss):
            print("Early stopping triggered.")
            break

    # 6. Save History
    hist_path = os.path.join(args.out_dir, "ptbxl_training_history.json")
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)
    print(f"Saved training history to {hist_path}")

    # 7. Final Evaluation on Test Set
    print("\nLoading best model for test set evaluation...")
    checkpoint = torch.load(best_model_path, map_location=device)
    model.load_state_dict(checkpoint["model_state_dict"])

    test_loss, test_preds, test_targets = evaluate(model, test_loader, criterion, device)
    test_metrics = compute_classification_metrics(
        test_targets.numpy(), test_preds.numpy(), labels=list(idx_to_label.values())
    )
    print(f"Test Loss: {test_loss:.4f}, Test F1: {test_metrics['f1']:.4f}, Acc: {test_metrics['accuracy']:.4f}")

    # 8. Save Reports
    cm_path = os.path.join(args.out_dir, "ptbxl_confusion_matrix.png")
    rep_path = os.path.join(args.out_dir, "ptbxl_classification_report.txt")
    
    save_confusion_matrix(
        test_targets.numpy(),
        test_preds.numpy(),
        labels=[idx_to_label[i] for i in range(num_classes)],
        out_path=cm_path,
        title="PTB-XL Test Confusion Matrix",
    )
    save_classification_report(
        test_targets.numpy(),
        test_preds.numpy(),
        labels=[idx_to_label[i] for i in range(num_classes)],
        out_path=rep_path,
    )
    print(f"Saved confusion matrix to {cm_path}")
    print(f"Saved classification report to {rep_path}")


if __name__ == "__main__":
    main()
