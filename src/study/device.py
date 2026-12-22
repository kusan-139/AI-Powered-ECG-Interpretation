"""Probe the selected accelerator before any optimizer is created."""
import argparse
import json
import os

import torch


def preflight(name="auto"):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    if name != "cpu" and os.environ["CUBLAS_WORKSPACE_CONFIG"] not in (":4096:8", ":16:8"):
        raise ValueError("Use CUBLAS_WORKSPACE_CONFIG=:4096:8 or :16:8 before starting Python.")
    devices = []
    if torch.cuda.is_available():
        for i in range(torch.cuda.device_count()):
            free, total = torch.cuda.mem_get_info(i)
            devices.append(dict(index=i, name=torch.cuda.get_device_name(i), free_bytes=free, total_bytes=total))
    report = dict(torch=str(torch.__version__), cuda=torch.version.cuda, devices=devices)
    print(json.dumps(report), flush=True)
    if name == "auto":
        name = "cuda:0"
    device = torch.device(name)
    if device.type == "cuda":
        index = device.index or 0
        if index >= len(devices):
            raise RuntimeError(f"{name} unavailable in PyTorch {torch.__version__}. Check nvidia-smi, "
                               "select a CUDA-enabled torch build and rerun preflight. CPU requires --device cpu.")
        device = torch.device("cuda", index)
        torch.cuda.set_device(device)
    elif name != "cpu":
        raise ValueError("Use auto, cuda:N or explicit cpu.")
    layer = torch.nn.Linear(8, 4).to(device)
    x = torch.ones(4, 8, device=device, requires_grad=True)
    layer(x).square().mean().backward()
    if x.grad.device != device or not torch.isfinite(x.grad).all() or layer.weight.device != device:
        raise RuntimeError("Allocation or backward verification failed.")
    report.update(device=str(device), backend=device.type, backward=True)
    print(json.dumps(report), flush=True)
    return device, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="auto")
    preflight(parser.parse_args().device)
