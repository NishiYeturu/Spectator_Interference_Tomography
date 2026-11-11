"""3-D bimanual ALOHA tasks (MuJoCo) with the released ACT policies, for the NumPy executor.

- Tasks: ``transfer_cube`` and ``insertion`` from ``gym_aloha``, 50 Hz control, 400 steps per
  episode (the length the released policies were evaluated with), success = reward 4.
- Policies: ACT (chunk length 100, ResNet-18 on the 480x640 top camera plus 14 joint positions),
  deterministic at inference (the VAE latent is zero). The checkpoints store their normalization
  statistics inside ``model.safetensors``; they are applied here by hand.
- Environments run in worker processes. Images and joint positions go through shared memory.
- ``feat`` for the drift and learned scores: the top image in grayscale averaged over 20x20
  pixel blocks (24x32 values in [0, 1]) followed by the 14 joint positions standardized with the
  policy's own statistics.

    run = make("transfer_cube", batch=50, policy_dir=..., workers=8)
    logs, tau = run(settings(...), seed)
    summary = summarize(logs, run.solved)
"""

from __future__ import annotations

import json
import multiprocessing as mp
import os
from multiprocessing import shared_memory
from pathlib import Path
from typing import Any

import numpy as np

from reckon import executor_np

TASKS = ("transfer_cube", "insertion")
EPISODE_STEPS = int(os.environ.get("RECKON_ALOHA_STEPS", 400))  # shorter only for smoke tests
IMG = (480, 640, 3)
QPOS = 14
BLOCK = 20
FEAT_DIM = (IMG[0] // BLOCK) * (IMG[1] // BLOCK) + QPOS
SEED_STRIDE = 10_000  # environment b of a run with seed s resets with seed s * SEED_STRIDE + b


def _worker(task: str, idx: list[int], conn: Any, shm_names: tuple[str, str], b: int) -> None:
    os.environ.setdefault("MUJOCO_GL", "egl")
    from gym_aloha.env import AlohaEnv

    shm_img = shared_memory.SharedMemory(name=shm_names[0])
    shm_q = shared_memory.SharedMemory(name=shm_names[1])
    img = np.ndarray((b, *IMG), np.uint8, buffer=shm_img.buf)
    qpos = np.ndarray((b, QPOS), np.float64, buffer=shm_q.buf)
    envs = {i: AlohaEnv(task=task, obs_type="pixels_agent_pos") for i in idx}
    try:
        while True:
            cmd, arg = conn.recv()
            if cmd == "reset":
                for i, e in envs.items():
                    o, _ = e.reset(seed=arg * SEED_STRIDE + i)
                    img[i] = o["pixels"]["top"]
                    qpos[i] = o["agent_pos"]
                conn.send(None)
            elif cmd == "step":
                action, active = arg
                succ = {}
                for i, e in envs.items():
                    if active[i]:
                        o, r, term, _, _ = e.step(action[i].astype(np.float64))
                        img[i] = o["pixels"]["top"]
                        qpos[i] = o["agent_pos"]
                        succ[i] = bool(term)
                conn.send(succ)
            elif cmd == "close":
                break
    finally:
        del img, qpos
        shm_img.close()
        shm_q.close()
        conn.close()


class EnvPool:
    """``batch`` ALOHA environments in ``workers`` processes."""

    def __init__(self, task: str, batch: int, workers: int, qpos_mean: np.ndarray, qpos_std: np.ndarray) -> None:
        if task not in TASKS:
            raise ValueError(task)
        self.num_envs = batch
        self.qm, self.qs = qpos_mean.astype(np.float32), qpos_std.astype(np.float32)
        self._shm = (
            shared_memory.SharedMemory(create=True, size=int(np.prod(IMG)) * batch),
            shared_memory.SharedMemory(create=True, size=QPOS * 8 * batch),
        )
        self.img = np.ndarray((batch, *IMG), np.uint8, buffer=self._shm[0].buf)
        self.qpos = np.ndarray((batch, QPOS), np.float64, buffer=self._shm[1].buf)
        ctx = mp.get_context("spawn")
        groups = [list(range(batch))[w::workers] for w in range(min(workers, batch))]
        self._conns, self._procs = [], []
        for g in groups:
            parent, child = ctx.Pipe()
            pr = ctx.Process(target=_worker, args=(task, g, child, (self._shm[0].name, self._shm[1].name), batch), daemon=True)
            pr.start()
            self._conns.append(parent)
            self._procs.append(pr)
        self.solved = np.zeros(batch, bool)
        self.t = 0

    def _obs(self) -> tuple[dict[str, np.ndarray], np.ndarray]:
        q = ((self.qpos.astype(np.float32) - self.qm) / self.qs).astype(np.float32)
        g = self.img.astype(np.float32).mean(axis=-1)
        h, w = IMG[0] // BLOCK, IMG[1] // BLOCK
        g = g.reshape(-1, h, BLOCK, w, BLOCK).mean(axis=(2, 4)) / 255.0
        feat = np.concatenate([g.reshape(len(g), -1), q], axis=1).astype(np.float32)
        return {"img": self.img, "qpos": self.qpos}, feat

    def reset(self, seed: int) -> tuple[dict[str, np.ndarray], np.ndarray]:
        for c in self._conns:
            c.send(("reset", seed))
        for c in self._conns:
            c.recv()
        self.solved[:] = False
        self.t = 0
        return self._obs()

    def step(self, action: np.ndarray, active: np.ndarray) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray]:
        for c in self._conns:
            c.send(("step", (action, active)))
        done = np.zeros(self.num_envs, bool)
        for c in self._conns:
            for i, s in c.recv().items():
                if s:
                    self.solved[i] = True
                    done[i] = True
        self.t += 1
        if self.t >= EPISODE_STEPS:
            done |= active
        obs, feat = self._obs()
        return obs, feat, done

    def close(self) -> None:
        for c in self._conns:
            try:
                c.send(("close", None))
            except (BrokenPipeError, OSError):
                pass
        for pr in self._procs:
            pr.join(timeout=10)
        del self.img, self.qpos
        for s in self._shm:
            s.close()
            s.unlink()


class ActPolicy:
    """A released ACT checkpoint. ``__call__(obs, active) -> [B, 100, 14]`` (zeros where inactive)."""

    def __init__(self, policy_dir: str | Path, device: str | None = None) -> None:
        import torch
        from lerobot.configs.types import FeatureType, PolicyFeature
        from lerobot.policies.act.configuration_act import ACTConfig
        from lerobot.policies.act.modeling_act import ACTPolicy
        from safetensors.torch import load_file

        self.torch = torch
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        root = Path(policy_dir)
        cfg = json.loads((root / "config.json").read_text())

        def feats(d: dict) -> dict:
            return {k: PolicyFeature(type=FeatureType[v["type"]], shape=tuple(v["shape"])) for k, v in d.items()}

        skip = {"type", "input_features", "output_features", "normalization_mapping", "device"}
        keep = {k: v for k, v in cfg.items() if k in ACTConfig.__dataclass_fields__ and k not in skip}
        c = ACTConfig(**keep, input_features=feats(cfg["input_features"]), output_features=feats(cfg["output_features"]),
                      device=self.device)  # fmt: skip
        c.pretrained_backbone_weights = None  # every weight comes from the checkpoint
        self.policy = ACTPolicy(c)
        sd = load_file(str(root / "model.safetensors"))
        norm = {k: v for k, v in sd.items() if k.startswith(("normalize", "unnormalize"))}
        missing, unexpected = self.policy.load_state_dict({k: v for k, v in sd.items() if k not in norm}, strict=False)
        if missing or unexpected:
            raise RuntimeError(f"checkpoint mismatch: missing={missing} unexpected={unexpected}")
        self.policy.to(self.device).eval()
        d = self.device
        self.im_m = norm["normalize_inputs.buffer_observation_images_top.mean"].to(d)
        self.im_s = norm["normalize_inputs.buffer_observation_images_top.std"].to(d)
        self.st_m = norm["normalize_inputs.buffer_observation_state.mean"].to(d)
        self.st_s = norm["normalize_inputs.buffer_observation_state.std"].to(d)
        self.a_m = norm["unnormalize_outputs.buffer_action.mean"].to(d)
        self.a_s = norm["unnormalize_outputs.buffer_action.std"].to(d)
        self.chunk_size = int(cfg["chunk_size"])
        self.max_batch = 64

    def qpos_stats(self) -> tuple[np.ndarray, np.ndarray]:
        return self.st_m.cpu().numpy().ravel(), self.st_s.cpu().numpy().ravel()

    def __call__(self, obs: dict[str, np.ndarray], active: np.ndarray) -> np.ndarray:
        torch = self.torch
        b = len(active)
        out = np.zeros((b, self.chunk_size, QPOS), np.float32)
        idx = np.flatnonzero(active)
        for s in range(0, len(idx), self.max_batch):
            j = idx[s : s + self.max_batch]
            with torch.no_grad():
                img = torch.from_numpy(obs["img"][j]).to(self.device).permute(0, 3, 1, 2).float() / 255.0
                st = torch.from_numpy(obs["qpos"][j]).to(self.device).float()
                batch = {"observation.images.top": (img - self.im_m) / self.im_s,
                         "observation.state": (st - self.st_m) / self.st_s}  # fmt: skip
                a = self.policy.predict_action_chunk(batch) * self.a_s + self.a_m
            out[j] = a.float().cpu().numpy()
        return out


def make(task: str, batch: int, policy_dir: str | Path, workers: int = 4, device: str | None = None) -> Any:
    """Returns ``run(settings, seed, log_features=False) -> (logs, final_tau)``; ``run.solved`` holds the
    success flags of the last run and ``run.close()`` stops the workers."""
    pol = ActPolicy(policy_dir, device)
    pool = EnvPool(task, batch, workers, *pol.qpos_stats())

    def run(p: dict[str, Any], seed: int, log_features: bool = False) -> tuple[dict[str, np.ndarray], float]:
        logs, tau = executor_np.rollout(pol, pool, p, EPISODE_STEPS, seed, log_features=log_features)
        run.solved = pool.solved.copy()
        return logs, tau

    run.solved = np.zeros(batch, bool)
    run.close = pool.close
    run.policy = pol
    return run


def summarize(logs: dict[str, np.ndarray], solved: np.ndarray) -> dict[str, np.ndarray]:
    return executor_np.summarize(logs, solved)
