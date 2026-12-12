"""GPS_INTEGRITY slow-drift CUSUM: capped so a brief jump does not alert for minutes."""
import random
from types import SimpleNamespace

import pytest

from app.ids.base import AnalysisContext
from app.ids.gps import GPSIntegrityDetector
from app.ids.stats import CUSUM

START = 60.0
M_PER_DEG = 111194.9


def _fly(offset_m, duration_s, hz=5):
    """Run the detector on a 10 m/s flight; offset_m(t) is the GPS error in metres. Returns [(t, result)]."""
    rng = random.Random(1)
    det = GPSIntegrityDetector({})
    ctx = AnalysisContext(registry=None, config=None, vehicle_sysid=1)
    out = []
    for i in range(int(duration_s * hz)):
        t = i / hz
        ctx.mono, ctx.t = t, 1e9 + t
        lat = 12.9 + 10 * t / M_PER_DEG
        gps_lat = lat + (offset_m(t) + rng.gauss(0, 0.4)) / M_PER_DEG

        def ev(name, **fields):
            return SimpleNamespace(msg_name=name, fields=fields, idx=i, sysid=1, compid=1)

        det.process(ev("GLOBAL_POSITION_INT", lat=int(lat * 1e7), lon=775000000, vx=1000, vy=0, alt=0), ctx)
        out += [(t, r) for r in det.process(ev("GPS_RAW_INT", fix_type=3, satellites_visible=14, eph=80, vel=1000,
                                               lat=int(gps_lat * 1e7), lon=775000000), ctx)]
    return out


@pytest.mark.parametrize("hz", [2, 5, 10])
@pytest.mark.parametrize("jump_s", [1, 2, 6])
def test_brief_jump_stops_alerting_soon_after_it_ends(jump_s, hz):
    end = START + jump_s
    out = _fly(lambda t: 180 if START <= t < end else 0, 300, hz)
    assert any(r.title == "GPS position jump" for _, r in out)
    assert max(t for t, _ in out) <= end + 20


def test_slow_drift_is_still_suspected():
    out = _fly(lambda t: min(60.0, max(0.0, 0.8 * (t - START))), 120)
    suspected = [t for t, r in out if r.state == "SUSPECTED"]
    assert suspected and suspected[0] <= START + 12


@pytest.mark.parametrize("hz", [2, 5, 10])
@pytest.mark.parametrize("offset", [10, 12, 14])
def test_held_offset_below_the_position_limit_is_still_suspected(offset, hz):
    """Too tight a cap drains before the 3 s persistence at 10 Hz and loses these."""
    out = _fly(lambda t: offset if t >= START else 0, 80, hz)
    assert any(r.state == "SUSPECTED" for _, r in out)


def test_cusum_cap_is_optional():
    capped, free = CUSUM(1.0, 12.0, cap=24.0), CUSUM(1.0, 12.0)
    for c in (capped, free):
        c.update(180.0)
    assert capped.s == 24.0 and capped.alarm
    assert free.s == 179.0
