"""Run one of Dot's scene scripts with Blender set to render on the GPU.

  python run_scene.py scene.py

A scene that can't have the GPU stops with an error. Blender would otherwise use the
CPU without saying so, and take hours.
"""

import os
import runpy
import sys

import bpy  # noqa: F401  (first: it's what makes _cycles importable)
import _cycles


def gpu() -> str:
    """The fastest way in to the card: OptiX, or CUDA if the driver lacks it."""
    for kind in ("OPTIX", "CUDA"):
        if any(device[1] == kind for device in _cycles.available_devices(kind)):
            return kind
    sys.exit("Blender can't see a GPU, so nothing was rendered. This one is for Cyrus to fix.")


# DEVICE=CPU is for trying this out on a machine with no GPU.
device = os.environ.get("DEVICE") or gpu()
# Holds whatever the script does to the preferences or the scene, factory reset included.
_cycles.set_device_override(device)
print(f"Rendering on {device}", flush=True)

script = sys.argv[1]
sys.argv = [script]
sys.path.insert(0, os.getcwd())
runpy.run_path(script, run_name="__main__")
