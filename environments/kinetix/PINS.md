# Pinned upstream for the Kinetix study

| What | Pin |
|---|---|
| Real-time-chunking Kinetix code (MIT) | `Physical-Intelligence/real-time-chunking-kinetix` at `9296f31d62d5bfeb5779dcb2f9bcf71ca37f448b` |
| Kinetix (MIT), as that repository's submodule | `cf7453ea103fa0b77348af1a39f689c658161613` |
| Policies | `gs://rtc-assets/bc/31/policies/worlds_l_<level>.pkl`, checksums in `policies.SHA256SUMS` |
| Python | 3.11 |
| JAX / jaxlib / Flax | 0.4.35 / 0.4.34 / 0.10.2, CPU build |
| Other packages | `requirements-cpu.txt`: upstream's `uv.lock` exported with the GPU packages removed |

Step 31 is the last released training step and the default of upstream's evaluation script.

## Build

```bash
git clone --recurse-submodules https://github.com/Physical-Intelligence/real-time-chunking-kinetix rtc
git -C rtc checkout 9296f31d62d5bfeb5779dcb2f9bcf71ca37f448b && git -C rtc submodule update --init
uv venv .venv --python 3.11
VIRTUAL_ENV=.venv uv pip install -r environments/kinetix/requirements-cpu.txt
VIRTUAL_ENV=.venv uv pip install --no-deps -e rtc/third_party/kinetix -e .
mkdir -p policies && for l in $(cut -d/ -f2 environments/kinetix/policies.SHA256SUMS); do
  curl -sSLo policies/$l https://storage.googleapis.com/rtc-assets/bc/31/policies/$l; done
(cd . && sed 's#policies/#policies/#' environments/kinetix/policies.SHA256SUMS | sha256sum -c -)
export RECKON_RTC_DIR=$PWD/rtc RECKON_RTC_POLICIES=$PWD/policies JAX_PLATFORMS=cpu
```
