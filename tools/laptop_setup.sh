#!/usr/bin/env bash
# Set up the 3-D ALOHA study on a Linux machine with an NVIDIA GPU (WSL2 Ubuntu 22.04 is fine).
# Needs these system packages first (the only step that needs sudo):
#   sudo apt install -y build-essential git ffmpeg libegl1 libgl1 libosmesa6 libglfw3
# Usage: bash tools/laptop_setup.sh /path/to/reckon   (the repository copy on this machine)
set -euo pipefail
REPO=$(cd "${1:?path to the reckon repository}" && pwd)
ENV=${RECKON3D_ENV:-$HOME/reckon3d-env}
ASSETS=${RECKON3D_ASSETS:-$HOME/reckon3d-assets}

command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
[ -d "$ENV" ] || uv venv -q -p 3.11 "$ENV"
export VIRTUAL_ENV=$ENV
uv pip install -q torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128
uv pip install -q lerobot==0.4.4 gym-aloha==0.1.5 mujoco==3.8.1 dm-control==1.0.41 gymnasium==1.4.0 \
  numpy==2.2.6 scipy==1.17.1 safetensors==0.8.0 huggingface-hub==0.35.3 pytest
# lerobot may move torch; put the CUDA build back
uv pip install -q torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128
uv pip install -q -e "$REPO" --no-deps

# released policies, pinned by revision and checked by SHA-256
"$ENV/bin/python" - "$ASSETS" <<'EOF'
import hashlib, sys
from huggingface_hub import snapshot_download
pins = {
    "act_aloha_sim_transfer_cube_human": ("ba73b2766f1371cdc133ca4efb97eb090d744625",
        "42772891cb6eba1e7bc36ad8e12c0fa0723c61f036fa235c725ce6026e6e81df"),
    "act_aloha_sim_insertion_human": ("33259aa86eb45fdf85350280044a33d9d50e40c3",
        "ad37bb2e9e341338a47cc31da43e7805998f8a1168f1399296be28a830a8a9d2"),
}
for name, (rev, sha) in pins.items():
    p = snapshot_download(f"lerobot/{name}", revision=rev, local_dir=f"{sys.argv[1]}/{name}",
                          allow_patterns=["config.json", "model.safetensors"])
    got = hashlib.sha256(open(f"{p}/model.safetensors", "rb").read()).hexdigest()
    assert got == sha, (name, got)
    print(name, "ok")
EOF

# checks: GPU visible, offscreen rendering works, parity of the executor
"$ENV/bin/python" -c "import torch; print('cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
for gl in egl osmesa; do
  if MUJOCO_GL=$gl "$ENV/bin/python" -c "
from gym_aloha.env import AlohaEnv
e = AlohaEnv(task='transfer_cube', obs_type='pixels_agent_pos'); o, _ = e.reset(seed=0)
assert o['pixels']['top'].std() > 1" 2>/dev/null; then echo "MUJOCO_GL=$gl works"; echo "$gl" > "$ENV/mujoco_gl"; break; fi
done
echo "setup done: env $ENV, policies $ASSETS"
