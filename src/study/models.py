"""Compact, time-matched native-rate classifiers."""
import math

import torch
from torch import nn

from src.models.temporal import bidirectional_terminal_states

ARCHS = ("transformer", "resnet1d", "bilstm")
MODES = ("metadata", "age_sex", "height", "weight", "both", "estimated")
CONFIGS = [(a, r, "waveform") for r in (100, 500) for a in ARCHS]
CONFIGS += [("transformer", 100, mode) for mode in MODES]


def key(arch, rate, mode, seed):
    return f"{arch}-{rate}-{mode}-{seed}"


class BasicBlock(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.path = nn.Sequential(nn.Conv1d(width, width, 5, padding=2, bias=False),
                                  nn.BatchNorm1d(width), nn.ReLU(),
                                  nn.Conv1d(width, width, 5, padding=2, bias=False), nn.BatchNorm1d(width))

    def forward(self, x):
        return torch.relu(x + self.path(x))


class Classifier(nn.Module):
    def __init__(self, arch, rate, mode):
        super().__init__()
        if (arch, rate, mode) not in CONFIGS:
            raise ValueError("Unsupported architecture, rate or mode")
        self.arch, self.rate, self.mode = arch, rate, mode
        width = 32
        features = 0
        if mode != "metadata":
            factor = rate // 100
            layers = []
            for inputs, outputs, kernel, stride in [(12, 16, 9 * factor, 2 * factor),
                                                     (16, 24, 5, 2), (24, width, 5, 2)]:
                layers.extend([nn.Conv1d(inputs, outputs, kernel, stride, kernel // 2, bias=False),
                               nn.BatchNorm1d(outputs), nn.GELU()])
            if arch == "resnet1d":
                layers.extend(BasicBlock(width) for _ in range(3))
            self.stem = nn.Sequential(*layers)
            features = width
            if arch == "transformer":
                layer = nn.TransformerEncoderLayer(width, 4, 64, 0.1, batch_first=True, activation="gelu")
                self.encoder = nn.TransformerEncoder(layer, 1, enable_nested_tensor=False)
                phase = torch.arange(125)[:, None] * torch.exp(-math.log(10000) * torch.arange(0, width, 2) / width)
                self.register_buffer("position", torch.stack((phase.sin(), phase.cos()), -1).flatten(1))
            elif arch == "bilstm":
                self.encoder = nn.LSTM(width, 24, batch_first=True, bidirectional=True)
                features = 48
        if mode != "waveform":
            self.context = nn.Sequential(nn.Linear(12, 12), nn.GELU(), nn.Linear(12, 8), nn.GELU())
            features += 8
        self.head = nn.Linear(features, 5)

    def forward(self, x, context=None):
        features = []
        if x.shape[1:] != (12, 10 * self.rate):
            raise ValueError("Native ECG geometry mismatch")
        if self.mode != "metadata":
            tokens = self.stem(x).transpose(1, 2)
            if self.arch == "transformer":
                embedding = self.encoder(tokens + self.position).mean(1)
            elif self.arch == "bilstm":
                _, (hidden, _) = self.encoder(tokens)
                embedding = bidirectional_terminal_states(hidden)
            else:
                embedding = tokens.mean(1)
            features.append(embedding)
        if self.mode != "waveform":
            features.append(self.context(context))
        return self.head(torch.cat(features, dim=1))
