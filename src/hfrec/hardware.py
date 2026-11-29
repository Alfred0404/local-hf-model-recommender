"""Detect this machine's hardware for the UI panel (the eval always simulates it instead)."""

import os
import subprocess
import sys

from hfrec.schemas import Hardware


def ram_gb() -> float:
    try:
        if sys.platform == "darwin":
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"])) / 1e9
        if sys.platform.startswith("linux"):
            return int(open("/proc/meminfo").readline().split()[1]) / 1e6
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return 8.0  # unknown: assume a modest laptop


def detect() -> Hardware:
    import torch
    ram = round(ram_gb(), 1)
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        return Hardware(vram_gb=round(props.total_memory / 1e9, 1), ram_gb=ram, gpu_name=props.name, backend="cuda")
    if torch.backends.mps.is_available():
        return Hardware(vram_gb=None, ram_gb=ram, gpu_name="Apple GPU (unified memory)", backend="mps")
    return Hardware(vram_gb=None, ram_gb=ram, backend="cpu")
