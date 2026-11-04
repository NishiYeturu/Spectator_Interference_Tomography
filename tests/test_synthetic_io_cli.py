import json
import math
from pathlib import Path

import numpy as np
import pytest

from sit import cli
from sit.calibrate import DelayedQuantileTracker, FixedThreshold, PACThreshold, SplitConformal
from sit.features import FeatureConfig
from sit.io import load_bundle, read_windows_csv, save_bundle, write_windows_csv
from sit.models import SITForecast
from sit.synthetic import InterferenceEpisode, SyntheticConfig, simulate
from sit.windows import windows_from_requests


def test_simulation_is_deterministic_and_valid() -> None:
    cfg = SyntheticConfig(duration_s=600.0, warmup_s=60.0, episodes_per_hour=20.0)
    a, b = simulate(cfg, 1), simulate(cfg, 1)
    np.testing.assert_array_equal(a.latency, b.latency)
    assert (a.latency > 0).all()
    assert (np.diff(a.t_arrival) >= 0).all()
    for ep in a.episodes:
        assert cfg.warmup_s <= ep.start_s and ep.end_s <= cfg.duration_s
    c = simulate(cfg, 2)
    assert not np.array_equal(a.latency, c.latency)


def test_interference_slows_service() -> None:
    quiet = SyntheticConfig(duration_s=900.0, episodes_per_hour=0.0)
    noisy = SyntheticConfig(
        duration_s=900.0, episodes_per_hour=30.0, warmup_s=30.0, slowdown_per_intensity=1.5
    )
    assert np.median(simulate(noisy, 3).latency) > np.median(simulate(quiet, 3).latency)
    assert simulate(quiet, 3).episodes == []


def test_episode_profile() -> None:
    ep = InterferenceEpisode(start_s=10.0, ramp_s=10.0, plateau_s=20.0, intensity=0.5)
    t = np.array([5.0, 15.0, 25.0, 45.0, 55.0])
    np.testing.assert_allclose(ep.level(t), [0.0, 0.25, 0.5, 0.25, 0.0])
    step = InterferenceEpisode(start_s=0.0, ramp_s=0.0, plateau_s=5.0, intensity=1.0)
    np.testing.assert_allclose(step.level(np.array([1.0, 6.0])), [1.0, 0.0])


def _fit_bundle(tmp: Path) -> tuple[Path, list[Path], float]:
    paths = []
    for seed in range(4):
        run = simulate(SyntheticConfig(duration_s=900.0, warmup_s=60.0), seed)
        s = windows_from_requests(run.t_complete, run.latency, 10.0, t0=0.0, t1=900.0)
        p = tmp / f"w{seed}.csv"
        write_windows_csv(s, p)
        paths.append(p)
    slo = float(np.nanquantile(read_windows_csv(paths[0], 10.0).quantile(0.95), 0.9))
    return tmp / "det.json", paths, slo


def test_windows_csv_roundtrip(tmp_path: Path) -> None:
    run = simulate(SyntheticConfig(duration_s=300.0, warmup_s=30.0), 9)
    s = windows_from_requests(run.t_complete, run.latency, 10.0, t0=0.0, t1=300.0)
    write_windows_csv(s, tmp_path / "w.csv")
    back = read_windows_csv(tmp_path / "w.csv", 10.0)
    np.testing.assert_array_equal(back.n, s.n)
    np.testing.assert_allclose(back.q, s.q, equal_nan=True)


@pytest.mark.parametrize("cal", ["track", "split", "pac"])
def test_bundle_roundtrip(tmp_path: Path, cal: str) -> None:
    out, paths, slo = _fit_bundle(tmp_path)
    train = [read_windows_csv(p, 10.0) for p in paths[:2]]
    model = SITForecast(FeatureConfig(slo=slo), horizon=6)
    model.fit(train)
    scores = model.score_series(read_windows_csv(paths[2], 10.0))
    calib = {
        "track": DelayedQuantileTracker(0.05),
        "split": SplitConformal(0.05),
        "pac": PACThreshold(0.2, 0.2),
    }[cal]
    calib.fit(scores[np.isfinite(scores)])
    save_bundle(out, model, calib, n_min=20)
    m2, c2, n_min = load_bundle(out)
    assert n_min == 20 and type(c2) is type(calib)
    assert c2.threshold == pytest.approx(calib.threshold) or (
        math.isinf(c2.threshold) and math.isinf(calib.threshold)
    )
    test = read_windows_csv(paths[3], 10.0)
    np.testing.assert_allclose(m2.score_series(test), model.score_series(test))


def test_bundle_errors(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        save_bundle(
            tmp_path / "x.json",
            SITForecast(FeatureConfig(slo=1.0), 6),
            SplitConformal(0.1),
            n_min=5,
        )
    out, paths, slo = _fit_bundle(tmp_path)
    model = SITForecast(FeatureConfig(slo=slo), horizon=6)
    model.fit([read_windows_csv(paths[0], 10.0)])
    with pytest.raises(TypeError):
        save_bundle(out, model, FixedThreshold(1.0), n_min=5)
    save_bundle(out, model, SplitConformal(0.1), n_min=5)
    payload = json.loads(out.read_text())
    payload["version"] = 999
    out.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        load_bundle(out)
    payload["version"] = 1
    payload["calibrator"]["kind"] = "nope"
    out.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        load_bundle(out)


def test_cli_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = simulate(SyntheticConfig(duration_s=600.0, warmup_s=60.0), 11)
    req = tmp_path / "req.csv"
    rows = ["t_complete,latency"] + [
        f"{float(t)!r},{float(x)!r}" for t, x in zip(run.t_complete, run.latency, strict=True)
    ]
    req.write_text("\n".join(rows) + "\n")
    assert (
        cli.main(
            ["windows", "--input", str(req), "--width", "10", "--out", str(tmp_path / "w.csv")]
        )
        == 0
    )
    out, paths, slo = _fit_bundle(tmp_path)
    assert (
        cli.main(
            [
                "fit",
                "--train",
                str(paths[0]),
                str(paths[1]),
                "--cal",
                str(paths[2]),
                "--width",
                "10",
                "--slo",
                str(slo),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    for kind in ("split", "pac"):
        assert (
            cli.main(
                [
                    "fit",
                    "--train",
                    str(paths[0]),
                    "--cal",
                    str(paths[2]),
                    "--width",
                    "10",
                    "--slo",
                    str(slo),
                    "--calibration",
                    kind,
                    "--alpha",
                    "0.2",
                    "--out",
                    str(tmp_path / f"{kind}.json"),
                ]
            )
            == 0
        )
    capsys.readouterr()
    assert (
        cli.main(["replay", "--detector", str(out), "--input", str(paths[3]), "--width", "10"]) == 0
    )
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("index,t_start,score")
    assert len(lines) == 1 + len(read_windows_csv(paths[3], 10.0))


def test_read_requests_csv_empty(tmp_path: Path) -> None:
    from sit.io import read_requests_csv

    p = tmp_path / "e.csv"
    p.write_text("t_complete,latency\n")
    t, lat = read_requests_csv(p)
    assert t.size == 0 and lat.size == 0
