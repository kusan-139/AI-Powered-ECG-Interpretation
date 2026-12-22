"""Loss reductions and single-process training shared by the ECG experiments."""

import math
import os
import random
from dataclasses import dataclass

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import DataLoader, RandomSampler


def loss_terms(logits, targets, criterion, mask=None):
    """Return the differentiable numerator and the actual reduction denominator."""
    if criterion.reduction != "mean":
        raise ValueError("The epoch runner expects a mean-reduction criterion.")
    if isinstance(criterion, nn.CrossEntropyLoss):
        if targets.ndim != 1 or logits.ndim != 2 or targets.dtype != torch.long or mask is not None:
            raise ValueError("Cross-entropy requires hard class indices. Use ignore_index for exclusions.")
        valid = targets != criterion.ignore_index
        numerator = F.cross_entropy(
            logits, targets, weight=criterion.weight, ignore_index=criterion.ignore_index,
            label_smoothing=criterion.label_smoothing, reduction="sum",
        )
        denominator = (valid.sum() if criterion.weight is None
                       else criterion.weight[targets[valid]].sum(dtype=torch.float64))
    elif isinstance(criterion, nn.BCEWithLogitsLoss):
        if logits.shape != targets.shape:
            raise ValueError("Multilabel BCE expects matching logit and target shapes.")
        if mask is not None:
            if mask.dtype != torch.bool or mask.shape != targets.shape:
                raise ValueError("BCE requires a boolean eligibility mask matching the targets.")
            # Replace excluded inputs before evaluating BCE so invalid targets cannot poison gradients.
            logits = logits.masked_fill(~mask, 0)
            targets = targets.masked_fill(~mask, 0)
        losses = F.binary_cross_entropy_with_logits(
            logits, targets, weight=criterion.weight, pos_weight=criterion.pos_weight, reduction="none",
        )
        if mask is not None:
            losses = losses[mask]
        numerator = losses.sum()
        denominator = losses.numel()
    else:
        raise TypeError("Supported criteria are CrossEntropyLoss and BCEWithLogitsLoss.")
    return numerator, float(denominator)


@dataclass
class EpochResult:
    loss: float
    loss_sum: float
    denominator: float
    processed_observations: int
    optimizer_steps: int
    logits: torch.Tensor | None
    targets: torch.Tensor | None


def run_epoch(model, loader, criterion, device, *, optimizer=None, accumulation_steps=1, collect=False):
    """Aggregate all processed batches; normalize each optimizer update over its full group."""
    if type(accumulation_steps) is not int or accumulation_steps < 1:
        raise ValueError("Gradient accumulation requires a positive integer number of batches.")
    if torch.distributed.is_available() and torch.distributed.is_initialized():
        raise ValueError("Distributed gradient and metric reduction are unsupported by this trainer.")
    model.train(optimizer is not None)
    loss_sums, denominators = [], []
    saved_logits, saved_targets = [], []
    processed = steps = 0
    pending_denominator = 0.0
    if optimizer is not None:
        optimizer.zero_grad(set_to_none=True)

    def update():
        nonlocal steps, pending_denominator
        if pending_denominator > 0:
            for group in optimizer.param_groups:
                for parameter in group["params"]:
                    if parameter.grad is not None:
                        parameter.grad.div_(pending_denominator)
            optimizer.step()
            steps += 1
        optimizer.zero_grad(set_to_none=True)
        pending_denominator = 0.0

    with torch.set_grad_enabled(optimizer is not None):
        for batch_index, batch in enumerate(loader, 1):
            # Prepared batches are (waveform, target, example_id[, eligibility_mask]).
            inputs, targets = batch[:2]
            targets = targets.to(device)
            mask = batch[3].to(device) if len(batch) == 4 else None
            if isinstance(inputs, (tuple, list)):
                logits = model(*(value.to(device) for value in inputs))
            else:
                logits = model(inputs.to(device))
            loss_sum, denominator = loss_terms(logits, targets, criterion, mask)
            numerator = loss_sum.item()
            if not math.isfinite(numerator) or not math.isfinite(denominator) or denominator < 0:
                raise ValueError("Training or evaluation produced an invalid loss reduction.")
            loss_sums.append(numerator)
            denominators.append(denominator)
            processed += len(targets)
            if collect:
                saved_logits.append(logits.detach().cpu())
                saved_targets.append(targets.detach().cpu())
            if optimizer is not None:
                if denominator or numerator:
                    loss_sum.backward()
                    pending_denominator += denominator
                if batch_index % accumulation_steps == 0:
                    update()
    if optimizer is not None and processed:
        update()

    denominator = math.fsum(denominators)
    if denominator <= 0:
        raise ValueError("The epoch has no effective targets for loss reduction.")
    total = math.fsum(loss_sums)
    return EpochResult(total / denominator, total, denominator, processed, steps,
                       torch.cat(saved_logits) if collect else None,
                       torch.cat(saved_targets) if collect else None)


def train_one_epoch(model, loader, criterion, optimizer, device):
    return run_epoch(model, loader, criterion, device, optimizer=optimizer).loss


def evaluate(model, loader, criterion, device):
    result = run_epoch(model, loader, criterion, device, collect=True)
    valid = result.targets != criterion.ignore_index
    return result.loss, result.logits.argmax(dim=1)[valid], result.targets[valid]


def seed_configuration(seed):
    return {"python": seed, "numpy": seed, "torch": seed, "cuda": seed, "sampler": seed,
            "loader": seed + 1, "validation_loader": seed + 2}


def seed_runtime(seed, *, threads, device):
    seeds = seed_configuration(seed)
    random.seed(seeds["python"])
    np.random.seed(seeds["numpy"])
    torch.manual_seed(seeds["torch"])
    if device.type == "cuda":
        torch.cuda.manual_seed_all(seeds["cuda"])
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    return seeds


def resolve_device(name):
    if name == "auto" or str(name).startswith("cuda"):
        from src.study.device import preflight
        return preflight(name)[0]
    device = torch.device(name)
    if device.type != "cpu":
        raise ValueError("Training supports CPU or a CUDA device.")
    return device


def runtime_settings(device, threads, workers):
    return {
        "device": str(device), "threads": threads, "workers": workers,
        "deterministic_algorithms": True, "cudnn_deterministic": True, "cudnn_benchmark": False,
        "cublas_workspace_config": os.environ.get("CUBLAS_WORKSPACE_CONFIG") if device.type == "cuda" else None,
        "hardware": torch.cuda.get_device_name(device) if device.type == "cuda" else "cpu",
        "cuda_version": torch.version.cuda if device.type == "cuda" else None,
        "cudnn_version": torch.backends.cudnn.version() if device.type == "cuda" else None,
        "sampler": "seeded_random_without_replacement", "worker_seeding": "torch_initial_seed_mod_2**32",
        "distributed": False,
    }


def seed_worker(worker_id):
    seed = torch.initial_seed() % 2**32
    random.seed(seed)
    np.random.seed(seed)


def make_loader(dataset, *, batch_size, workers, seeds, training):
    sampler = RandomSampler(dataset, generator=torch.Generator().manual_seed(seeds["sampler"])) if training else None
    key = "loader" if training else "validation_loader"
    return DataLoader(dataset, batch_size=batch_size, sampler=sampler, num_workers=workers,
                      worker_init_fn=seed_worker, generator=torch.Generator().manual_seed(seeds[key]))


class EarlyStopping:
    def __init__(self, patience=5, mode="min", delta=0.0):
        self.patience = patience
        self.mode = mode
        self.delta = delta
        self.best_score = None
        self.counter = 0
        self.early_stop = False

    def step(self, metric):
        previous = self.best_score
        improve = previous is None or (
            metric < previous - self.delta if self.mode == "min" else metric > previous + self.delta
        )
        if improve:
            self.best_score = metric
            self.counter = 0
        else:
            self.counter += 1
        self.early_stop = self.patience > 0 and self.counter >= self.patience
        return self.early_stop
