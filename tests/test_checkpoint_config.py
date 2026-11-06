"""Checkpoint/restore with deterministic replay, monitoring counters, and configuration checks."""

from __future__ import annotations

import datetime
import hashlib
import json
import pickle

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker
from sit.checkpoint import CheckpointError, load, save
from sit.config import ConfigError, MonitorConfig
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests


def _series(seed: int):
    run = simulate(SyntheticConfig(duration_s=1200.0, warmup_s=120.0), seed)
    return windows_from_requests(run.t_complete, run.latency, 10.0, t0=120.0, t1=1200.0)


@pytest.fixture(scope="module")
def fitted():
    train = [_series(s) for s in (1, 2)]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in train]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=10), horizon=4, ridge_lambda=1.0)
    model.fit(train)
    cal = _series(3)
    b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, 10)
    sc = model.score_series(cal)[window_classes(b, d, 4) == WindowClass.NORMAL]
    tr = DelayedQuantileTracker(0.05)
    tr.fit(sc)
    return model, tr, slo


def _decisions(det, series, start=0):
    return [(d.score, d.threshold, d.alarm) for d in list(det.run(series))[start:]]


def test_restore_continues_bit_for_bit(fitted, tmp_path):
    model, tr, slo = fitted
    test = _series(4)
    whole = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    ref = _decisions(whole, test)
    k = len(test) // 2
    a = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    first = [
        (d.score, d.threshold, d.alarm) for d in (a.update(w) for w in list(test.summaries())[:k])
    ]
    digest = save(a, tmp_path / "s.ckpt")
    assert len(digest) == 64
    b = load(tmp_path / "s.ckpt")
    rest = [
        (d.score, d.threshold, d.alarm) for d in (b.update(w) for w in list(test.summaries())[k:])
    ]
    assert first + rest == ref
    assert b.stats.windows == len(test) == whole.stats.windows
    assert b.stats.as_dict() == whole.stats.as_dict()


def test_counters_are_consistent(fitted):
    model, tr, slo = fitted
    test = _series(5)
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    alarms = sum(d.alarm for d in det.run(test))
    st = det.stats
    assert st.windows == len(test) and st.alarms == alarms
    assert st.feedback_normal + st.feedback_other == len(test) - 4
    assert 0 <= st.false_alarms_applied <= st.feedback_normal
    assert st.alerts_opened <= st.alarms


def test_corrupt_or_foreign_checkpoints_are_refused(fitted, tmp_path):
    model, tr, slo = fitted
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    p = tmp_path / "s.ckpt"
    save(det, p)
    raw = bytearray(p.read_bytes())
    raw[-10] ^= 0xFF
    p.write_bytes(bytes(raw))
    with pytest.raises(CheckpointError, match="SHA-256"):
        load(p)
    (tmp_path / "x.ckpt").write_bytes(b"not a checkpoint")
    with pytest.raises(CheckpointError):
        load(tmp_path / "x.ckpt")
    payload = pickle.dumps({"when": datetime.date(2020, 1, 1)})
    head = {"format": "sit-checkpoint", "version": 1, "sha256": hashlib.sha256(payload).hexdigest()}
    (tmp_path / "y.ckpt").write_bytes(json.dumps(head).encode() + b"\n" + payload)
    with pytest.raises(CheckpointError, match="not allowed"):
        load(tmp_path / "y.ckpt")


def test_config_reports_every_problem():
    MonitorConfig(width_s=15, slo_s=1.6).validate()
    bad = MonitorConfig(width_s=0, slo_s=float("nan"), horizon=0, n_min=0, alpha=1.0,
                        eta_frac=0.0, margin=-1.0, levels=(0.9, 0.5), label_delay=-1)  # fmt: skip
    with pytest.raises(ConfigError) as e:
        bad.validate()
    joined = " ".join(e.value.problems)
    for word in ("width_s", "slo_s", "alpha", "eta_frac", "margin", "horizon", "n_min", "levels",
                 "label_delay"):  # fmt: skip
        assert word in joined
    with pytest.raises(ConfigError, match="not tracked"):
        MonitorConfig(width_s=15, slo_s=1.0, levels=(0.5, 0.75, 0.9)).validate()
    # A label delay shorter than a valid horizon would read the future.
    with pytest.raises(ConfigError, match="label_delay"):
        MonitorConfig(width_s=15, slo_s=1.0, horizon=4, label_delay=2).validate()
    MonitorConfig(width_s=15, slo_s=1.0, horizon=4, label_delay=12).validate()


def test_config_json_is_strict():
    cfg = MonitorConfig(width_s=300, slo_s=47.9, label_delay=6)
    assert MonitorConfig.from_json(cfg.to_json()) == cfg
    with pytest.raises(ConfigError, match="unknown key"):
        MonitorConfig.from_json(json.dumps({"width_s": 1, "slo_s": 1, "alpha_typo": 0.1}))
    with pytest.raises(ConfigError):
        MonitorConfig.from_json(json.dumps({"width_s": 1}))


# --- threat model: integrity versus authenticity (audit F14) ---------------------------------

KEY = b"0123456789abcdef-test-key"


def _saved(fitted, tmp_path, key=None):  # type: ignore[no-untyped-def]
    model, tr, slo = fitted
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    for w in list(_series(6).summaries())[:30]:
        det.update(w)
    p = tmp_path / "s.ckpt"
    save(det, p, key=key)
    return det, p


def test_truncated_checkpoints_are_refused(fitted, tmp_path):
    _, p = _saved(fitted, tmp_path)
    raw = p.read_bytes()
    for cut in (5, raw.index(b"\n"), raw.index(b"\n") + 1, len(raw) - 1):
        q = tmp_path / f"cut{cut}.ckpt"
        q.write_bytes(raw[:cut])
        with pytest.raises(CheckpointError):
            load(q)


def test_unsupported_versions_are_refused(fitted, tmp_path):
    _, p = _saved(fitted, tmp_path)
    head, _, payload = p.read_bytes().partition(b"\n")
    h = json.loads(head)
    for v in (0, 3, "2"):
        h["version"] = v
        p.write_bytes(json.dumps(h).encode() + b"\n" + payload)
        with pytest.raises(CheckpointError, match="unsupported"):
            load(p)


def test_a_rewritten_checkpoint_passes_the_hash_but_not_the_mac(fitted, tmp_path):
    det, p = _saved(fitted, tmp_path, key=KEY)
    assert load(p, key=KEY).stats.as_dict() == det.stats.as_dict()
    # An attacker who can write the store replaces the payload and recomputes the SHA-256.
    head = p.read_bytes().partition(b"\n")[0]
    h = json.loads(head)
    other = pickle.dumps(
        Detector(det.model, det.calibrator, slo=1e9, n_min=10, horizon=4), protocol=5
    )
    h["sha256"] = hashlib.sha256(other).hexdigest()
    p.write_bytes(json.dumps(h).encode() + b"\n" + other)
    assert load(p).slo == 1e9  # integrity alone accepts it: this is why keys exist
    with pytest.raises(CheckpointError, match="MAC"):
        load(p, key=KEY)


def test_keys_are_checked_before_anything_is_unpickled(fitted, tmp_path):
    _, p = _saved(fitted, tmp_path, key=KEY)
    with pytest.raises(CheckpointError, match="MAC"):
        load(p, key=b"another-key-of-16b")
    plain = tmp_path / "plain"
    plain.mkdir()
    _, q = _saved(fitted, plain)
    with pytest.raises(CheckpointError, match="not authenticated"):
        load(q, key=KEY)
    head, _, payload = p.read_bytes().partition(b"\n")
    h = json.loads(head)
    h["version"] = 1  # downgrading the header breaks the MAC too
    p.write_bytes(json.dumps(h).encode() + b"\n" + payload)
    with pytest.raises(CheckpointError, match="MAC"):
        load(p, key=KEY)
    evil = pickle.dumps({"when": datetime.date(2020, 1, 1)})
    h = {"format": "sit-checkpoint", "version": 2, "sha256": hashlib.sha256(evil).hexdigest(),
         "auth": "hmac-sha256", "mac": "0" * 64}  # fmt: skip
    p.write_bytes(json.dumps(h).encode() + b"\n" + evil)
    with pytest.raises(CheckpointError, match="MAC"):  # refused before the unpickler runs
        load(p, key=KEY)
    with pytest.raises(ValueError, match="16 bytes"):
        load(p, key=b"short")


def test_restored_detector_keeps_its_window_index(fitted, tmp_path):
    _, p = _saved(fitted, tmp_path, key=KEY)
    back = load(p, key=KEY)
    windows = list(_series(6).summaries())
    back.update(windows[30])  # the next window is accepted
    with pytest.raises(ValueError, match="consecutive"):
        back.update(windows[32])


def test_version_one_files_still_load(fitted, tmp_path):
    det, p = _saved(fitted, tmp_path)
    head, _, payload = p.read_bytes().partition(b"\n")
    h = json.loads(head)
    h["version"] = 1
    p.write_bytes(json.dumps(h).encode() + b"\n" + payload)
    assert load(p).stats.as_dict() == det.stats.as_dict()


# --- hardening found by the remediation's reliability audit -------------------------------------


def _crafted(body: bytes, version: int = 2) -> bytes:
    head = {"format": "sit-checkpoint", "version": version, "sit": "0",
            "sha256": hashlib.sha256(body).hexdigest()}  # fmt: skip
    return json.dumps(head).encode() + b"\n" + body


def _s(x: str) -> bytes:
    b = x.encode()
    return b"\x8c" + bytes([len(b)]) + b  # SHORT_BINUNICODE


@pytest.mark.parametrize("version", [1, 2])
def test_crafted_unkeyed_checkpoints_cannot_reach_os_system(tmp_path, version):
    marker = tmp_path / "ran"
    cmd = _s(f"touch {marker}") + b"\x85R."
    routes = [
        b"\x80\x05" + _s("sit.checkpoint") + _s("os.system") + b"\x93" + cmd,  # dotted name
        b"\x80\x05" + _s("sit") + _s("checkpoint.os.system") + b"\x93" + cmd,
        b"\x80\x05" + _s("sit.checkpoint") + _s("os") + b"\x93" + cmd,  # a module object
        b"\x80\x05" + _s("sit.checkpoint") + _s("save") + b"\x93" + cmd,  # a function
        (b"\x80\x05" + _s("builtins") + _s("getattr") + b"\x93" + _s("builtins") + _s("getattr")
         + b"\x93" + _s("sit") + _s("checkpoint") + b"\x93" + _s("os") + b"\x86R" + _s("system")
         + b"\x86R" + cmd),  # getattr chain
    ]  # fmt: skip
    for body in routes:
        path = tmp_path / "evil.ckpt"
        path.write_bytes(_crafted(body, version))
        with pytest.raises(CheckpointError, match="not allowed"):
            load(path)
        assert not marker.exists()


def test_every_registered_detector_round_trips_under_the_allowlist(tmp_path):
    from experiments.registry import METHODS

    train = [_series(s) for s in (1, 2)]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in train]), 0.9))
    test = list(_series(4).summaries())
    for m in METHODS:
        model = m.build(m.grid[0], slo, 4, 10)
        model.fit(train)
        tr = DelayedQuantileTracker(0.05)
        tr.fit(np.nan_to_num(model.score_series(_series(3)), nan=0.0))
        a, b = (Detector(model, tr, slo=slo, n_min=10, horizon=4) for _ in range(2))
        for w in test[:20]:
            a.update(w)
            b.update(w)
        save(a, tmp_path / f"{m.name}.ckpt")
        allow = ("sklearn",) if m.name == "gbt" else ()
        r = load(tmp_path / f"{m.name}.ckpt", allow=allow)
        for w in test[20:40]:
            assert (r.update(w).alarm, r.calibrator.threshold) == (
                b.update(w).alarm,
                b.calibrator.threshold,
            )


def test_concurrent_saves_to_one_path_never_leave_a_broken_file(fitted, tmp_path):
    import threading

    model, tr, slo = fitted
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    path = tmp_path / "shared.ckpt"
    save(det, path)
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            for _ in range(40):
                save(det, path)
        except BaseException as e:
            errors.append(e)

    def reader() -> None:
        try:
            for _ in range(80):
                load(path)
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=writer) for _ in range(4)] + [
        threading.Thread(target=reader) for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors[:3]
    assert not list(tmp_path.glob("*.tmp"))


def _bare_alias_payload(monkeypatch, alias: str, real: str, obj_factory):
    """A pickle naming ``alias.Probe`` where ``alias`` is registered in sys.modules as a bare
    name for the module ``real`` (as scikit-learn 1.7's compiled ``_loss`` is)."""
    import sys
    import types

    mod = types.ModuleType(real)
    probe = obj_factory()
    probe.__module__ = alias
    probe.__qualname__ = probe.__name__ = "Probe"
    mod.Probe = probe
    monkeypatch.setitem(sys.modules, alias, mod)
    return pickle.dumps(probe, protocol=5)


def _unpickle(payload: bytes, allow=()):
    import io

    from sit.checkpoint import _Unpickler

    return _Unpickler(io.BytesIO(payload), allow).load()


def test_a_class_under_a_bare_alias_of_an_allowed_module_loads(monkeypatch):
    # Python 3.10 CI (scikit-learn 1.7.2) refused GBT checkpoints: "_loss.CyHalfSquaredError".
    payload = _bare_alias_payload(monkeypatch, "_sitprobe", "sit._probe", lambda: type("P", (), {}))
    assert _unpickle(payload).__name__ == "Probe"
    payload = _bare_alias_payload(
        monkeypatch, "_sklprobe", "sklearn._probe", lambda: type("P", (), {})
    )
    with pytest.raises(CheckpointError):
        _unpickle(payload)  # sklearn is not allowed by default
    assert _unpickle(payload, allow=("sklearn",)).__name__ == "Probe"


def test_a_bare_alias_never_widens_the_allowlist(monkeypatch):
    # an alias of a module outside the allowed packages is refused
    payload = _bare_alias_payload(monkeypatch, "_osprobe", "os._probe", lambda: type("P", (), {}))
    with pytest.raises(CheckpointError):
        _unpickle(payload, allow=("sklearn",))

    # a function under an allowed alias is refused: classes only
    def make_function():
        def f():
            return None

        return f

    payload = _bare_alias_payload(monkeypatch, "_fnprobe", "sit._probe_fn", make_function)
    with pytest.raises(CheckpointError):
        _unpickle(payload)
    # a bare top-level module is not an alias of anything
    with pytest.raises(CheckpointError):
        _unpickle(pickle.dumps(pickle.Pickler, protocol=5), allow=("sklearn",))


def test_cythons_unpickler_of_an_allowed_compiled_class_loads():
    # scikit-learn 1.4.0, the oldest version pyproject.toml declares, pickles a GBT's loss object
    # as sklearn._loss._loss.__pyx_unpickle_CyHalfSquaredError(cls, checksum, state), a function,
    # so the allowlist refused every GBT checkpoint (found by the dependency-floor tests, which
    # run the round trip above with scikit-learn 1.4.0). NumPy pickles SeedlessSeedSequence the
    # same way in every supported version, so it is the stand-in here.
    from numpy.random.bit_generator import SeedlessSeedSequence

    payload = pickle.dumps(SeedlessSeedSequence(), protocol=5)
    assert b"__pyx_unpickle_SeedlessSeedSequence" in payload  # the path under test
    restored = _unpickle(payload, allow=("numpy.random.bit_generator",))
    assert type(restored) is SeedlessSeedSequence
    with pytest.raises(CheckpointError):
        _unpickle(payload)  # its package is not allowed by default


def test_a_function_named_like_cythons_unpickler_needs_its_class_allowed(monkeypatch):
    import io
    import sys
    import types

    from numpy.random import bit_generator

    from sit.checkpoint import _Unpickler

    name = "__pyx_unpickle_SeedlessSeedSequence"
    compiled = getattr(bit_generator, name)  # a real Cython-generated unpickler

    def find(cls_attr, fn):
        # an allowed module (under sit) holding a class and a function of the unpickler's name
        mod = types.ModuleType("sit._pyxprobe")
        if cls_attr is not None:
            mod.SeedlessSeedSequence = cls_attr
        setattr(mod, name, fn)
        monkeypatch.setitem(sys.modules, "sit._pyxprobe", mod)
        return _Unpickler(io.BytesIO(b""), ()).find_class("sit._pyxprobe", name)

    allowed = type("SeedlessSeedSequence", (), {"__module__": "sit._pyxprobe"})
    assert find(allowed, compiled) is compiled

    def python_function(*args):
        return None

    python_function.__name__ = python_function.__qualname__ = name
    impostor_class = type(name, (), {"__module__": "sit._pyxprobe"})
    for cls_attr, fn in [
        (allowed, python_function),  # a Python-level function is not Cython's
        (allowed, len),  # a callable bound under another name
        (allowed, impostor_class),  # a class is not an unpickler
        (allowed, 7),  # not callable
        (None, compiled),  # no class of that name in the module
        (3, compiled),  # not a class
        (pickle.Pickler, compiled),  # a class defined outside the allowed packages
    ]:
        with pytest.raises(CheckpointError):
            find(cls_attr, fn)


@pytest.mark.parametrize("field", ["width_s", "slo_s", "alpha", "eta_frac", "margin"])
@pytest.mark.parametrize("value", [True, False])
def test_booleans_are_not_numbers_in_a_configuration(field: str, value: bool) -> None:
    # Review C22: True and False passed as 1 and 0 for these fields, also from JSON.
    raw = {"width_s": 15, "slo_s": 1.0, field: value}
    with pytest.raises(ConfigError, match=field):
        MonitorConfig.from_json(json.dumps(raw))
    with pytest.raises(ConfigError, match=field):
        MonitorConfig(**raw).validate()  # type: ignore[arg-type]
