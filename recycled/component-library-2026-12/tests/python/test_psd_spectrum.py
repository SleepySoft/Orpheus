import math
import pytest
from test_estimation_components import ROOT, client, _cleanup, _run

@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_psd_spectrum_peak_bin(client) -> None:
    """1kHz 正弦 → 1023 点 Nyquist 映射的峰值接近 1kHz。"""
    n = 4800
    sine = [0.5 * math.sin(2 * math.pi * 1000.0 * i / 48000.0) for i in range(n)]
    probes = _run(client, "psd", {"smoothing": 4}, sine, component_sources=[ROOT / "recycled/component-library-2026-12/components/psd"])
    spec = [p for p in probes if p["node"] == "est" and p["param"] == "spectrum"]
    assert spec
    bins = spec[-1]["value"]
    assert isinstance(bins, list) and len(bins) == 1023
    peak = max(range(len(bins)), key=lambda k: bins[k])
    assert bins[peak] > 0.2
    peak_freq = peak * 24000 / (len(bins) - 1)
    assert 700 <= peak_freq <= 1300
