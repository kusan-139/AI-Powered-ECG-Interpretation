import random

import numpy as np
import pytest
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import DataLoader, Dataset, SubsetRandomSampler, TensorDataset

from src.training.trainer import EarlyStopping, make_loader, run_epoch, seed_configuration


CPU = torch.device("cpu")


@pytest.mark.parametrize("batch_size", [2, 4, 9])
@pytest.mark.parametrize("weight", [None, [0.25, 1.5, 4.0]])
def test_hard_ce_matches_direct_subset_and_ignore_index(batch_size, weight):
    logits = torch.randn(11, 3, generator=torch.Generator().manual_seed(8), dtype=torch.double)
    targets = torch.tensor([0, 1, 1, 2, -9, 0, 2, 2, -9, 1, 0])
    selection = [0, 2, 3, 4, 5, 6, 8]
    loader = DataLoader(TensorDataset(logits, targets), batch_size=batch_size,
                        sampler=SubsetRandomSampler(selection, generator=torch.Generator().manual_seed(71)))
    weights = torch.tensor(weight, dtype=torch.double) if weight is not None else None
    criterion = nn.CrossEntropyLoss(weight=weights, ignore_index=-9)
    result = run_epoch(nn.Identity(), loader, criterion, CPU)
    reference = criterion(logits[selection], targets[selection])
    assert result.loss == pytest.approx(reference.item(), abs=1e-12)
    assert result.denominator == (5 if weights is None else 10.0)
    assert result.processed_observations == 7


@pytest.mark.parametrize("batch_size", [1, 2, 4, 5])
def test_masked_weighted_bce_means_over_valid_elements(batch_size):
    logits = torch.tensor([[3., 1.], [2., 5.], [3., -1.], [3., 2.], [0., -1.]], dtype=torch.double)
    targets = torch.tensor([[0., 1.], [float("nan"), float("nan")], [1., 0.], [0., 1.], [1., 0.]], dtype=torch.double)
    mask = torch.tensor([[True, False], [False, False], [True, True], [False, True], [True, True]])
    weight = torch.tensor([0.3, 2.1], dtype=torch.double)
    positive_weight = torch.tensor([2.2, 0.6], dtype=torch.double)
    loader = DataLoader(TensorDataset(logits, targets, torch.arange(len(logits)), mask), batch_size=batch_size)
    result = run_epoch(nn.Identity(), loader, nn.BCEWithLogitsLoss(weight=weight, pos_weight=positive_weight), CPU)
    selected_logits = logits[mask]
    selected_targets = targets[mask]
    manual = (weight.expand_as(logits)[mask] * (
        selected_targets * positive_weight.expand_as(logits)[mask] * F.softplus(-selected_logits)
        + (1 - selected_targets) * F.softplus(selected_logits)
    )).mean()
    assert result.loss == pytest.approx(manual.item(), abs=1e-12)
    assert result.denominator == 6
    assert result.processed_observations == 5


def test_accumulated_update_matches_weighted_concatenation_and_flushes_partial_group():
    x = torch.arange(14, dtype=torch.double).view(7, 2) / 10
    y = torch.tensor([-9, -9, 2, 1, 0, 0, 2])
    criterion = nn.CrossEntropyLoss(weight=torch.tensor([0.25, 1.5, 4.0], dtype=torch.double), ignore_index=-9)
    model = nn.Linear(2, 3, dtype=torch.double)
    reference = nn.Linear(2, 3, dtype=torch.double)
    reference.load_state_dict(model.state_dict())
    optimizer = torch.optim.SGD(model.parameters(), lr=0.1)
    reference_optimizer = torch.optim.SGD(reference.parameters(), lr=0.1)
    loader = DataLoader(TensorDataset(x, y), batch_size=2)
    result = run_epoch(model, loader, criterion, CPU, optimizer=optimizer, accumulation_steps=3)
    for section in (slice(0, 6), slice(6, 7)):
        reference_optimizer.zero_grad()
        criterion(reference(x[section]), y[section]).backward()
        reference_optimizer.step()
    assert result.optimizer_steps == 2
    for actual, expected in zip(model.parameters(), reference.parameters()):
        torch.testing.assert_close(actual, expected, rtol=1e-12, atol=1e-12)


def test_no_effective_targets_fails_clearly():
    loader = DataLoader(TensorDataset(torch.ones(2, 2), torch.full((2,), -100)))
    with pytest.raises(ValueError, match="no effective targets"):
        run_epoch(nn.Identity(), loader, nn.CrossEntropyLoss(), CPU)


def test_masked_bce_accumulation_ignores_all_masked_microbatch():
    x = torch.arange(12, dtype=torch.double).reshape(6, 2) / 10
    mask = torch.tensor([[False, False], [False, False], [True, False], [True, True], [False, True], [True, True]])
    y = torch.where(mask, x.round().clamp(0, 1), float("nan"))
    model = nn.Linear(2, 2, dtype=torch.double)
    reference = nn.Linear(2, 2, dtype=torch.double)
    reference.load_state_dict(model.state_dict())
    optimizer = torch.optim.SGD(model.parameters(), lr=0.1)
    reference_optimizer = torch.optim.SGD(reference.parameters(), lr=0.1)
    criterion = nn.BCEWithLogitsLoss()
    loader = DataLoader(TensorDataset(x, y, torch.arange(len(x)), mask), batch_size=2)
    result = run_epoch(model, loader, criterion, CPU, optimizer=optimizer, accumulation_steps=3)
    criterion(reference(x)[mask], y[mask]).backward()
    reference_optimizer.step()
    assert result.optimizer_steps == 1
    assert result.denominator == mask.sum().item()
    for actual, expected in zip(model.parameters(), reference.parameters()):
        torch.testing.assert_close(actual, expected, rtol=1e-12, atol=1e-12)


class RandomObservations(Dataset):
    def __len__(self):
        return 7

    def __getitem__(self, index):
        return index, random.random(), np.random.random(), torch.rand(()).item()


def test_worker_and_sampler_randomness_reproduces():
    def batches(seed):
        loader = make_loader(RandomObservations(), batch_size=3, workers=1,
                             seeds=seed_configuration(seed), training=True)
        return torch.cat([torch.stack(columns, dim=1) for columns in loader])

    torch.testing.assert_close(batches(3), batches(3), rtol=0, atol=0)
    assert not torch.equal(batches(3), batches(4))


def test_early_stopping_uses_configured_direction_and_ties_do_not_replace_best():
    stop = EarlyStopping(patience=2, mode="max")
    assert [stop.step(score) for score in [0.1, 0.2, 0.2, 0.15]] == [False, False, False, True]
    assert stop.best_score == 0.2
