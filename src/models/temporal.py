"""Development-only temporal representations for the ECG architecture comparison."""

import torch
from torch import nn

from src.models.mitbih_model import MITBIHBeatModel
from src.models.ptbxl_model import AdvancedPTBXLModel


def bidirectional_terminal_states(hidden):
    """The forward terminal state ends at the last step; the reverse one ends at the first."""
    forward, reverse = hidden[-2], hidden[-1]
    return torch.cat((forward, reverse), dim=1)


class TerminalStatePTBXLModel(AdvancedPTBXLModel):
    """Preserve the final-timestep model's layers and use both terminal states."""

    def forward(self, x):
        x = self.pool1(self.res_block1(self.conv_in(x)))
        x = self.pool2(self.res_block2(x)).transpose(1, 2)
        _, (hidden, _) = self.lstm(x)
        return self.fc(self.dropout(bidirectional_terminal_states(hidden)))


RR_FEATURES = ("previous_rr_seconds", "preceding_rr_seconds", "previous_rr_valid", "preceding_rr_valid")


class RRContextMITBIHModel(MITBIHBeatModel):
    """Add two prior RR intervals and their availability to the same beat embedding."""

    def __init__(self, num_classes):
        super().__init__(num_classes)
        # Preserve the initialized beat weights and add zero-initialized context coefficients.
        beat_head = self.fc
        self.fc = nn.Linear(beat_head.in_features + len(RR_FEATURES), num_classes)
        with torch.no_grad():
            self.fc.weight.zero_()
            self.fc.weight[:, :beat_head.in_features].copy_(beat_head.weight)
            self.fc.bias.copy_(beat_head.bias)

    def forward(self, beat, rr):
        features = self.dropout(self.global_pool(self.features(beat)).squeeze(-1))
        return self.fc(torch.cat((features, rr), dim=1))
