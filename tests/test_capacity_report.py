"""Offline checks for memory constraints, expected shedding, timeouts and missing evidence."""
import json
import pytest
from tests.capacity_report import COUNTS, latency, profile


@pytest.fixture
def evidence(tmp_path):
    path = tmp_path/"0.5-512"
    path.mkdir()
    (path/"state.txt").write_text("running false 0 500000000 536870912 -1")
    (path/"driver.exit").write_text("0")
    (path/"counters.txt").write_text("""memory_max 536870912
swap_max max
swap_peak 0
cpu_max 50000 100000
peak_bytes 300000000
oom 0
oom_kill 0
rss_peak_kib 200000
rss_peak_kib 300000
usage_usec 1000000
nr_throttled 1
""")
    names = ["mitbih"]+[f"model{i}" for i in range(7)]
    hashes = {n:"f"*64 for n in names}
    rows = [dict(phase="ready", ms=100), dict(phase="inputs", checkpoints=hashes, files=hashes)]
    for phase, count in COUNTS.items():
        for i in range(count):
            row = dict(phase=phase, name=names[i%8], ms=i+1, status=200)
            if phase == "parallel4" and i%2:
                row.update(status=503, error="processing_busy")
            rows.append(row)
    rows.append(dict(phase="complete", quota=429, retry=True))
    (path/"events.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    return path


def replace(path, old, new):
    path.write_text(path.read_text().replace(old,new,1))


def test_successes_and_busy_are_separate(evidence):
    result = profile(evidence)
    assert result["result"] == "headroom"
    assert result["phases"]["parallel4"]["http"] == {"503":6,"200":6}
    assert result["phases"]["parallel4"]["p100_ms"] == 11
    assert latency(list(range(1,21)))["p95_ms"] == 19
    with pytest.raises(ValueError):
        latency([float("nan")])


@pytest.mark.parametrize("old,new", [("swap_peak 0","swap_peak 4096"),
                                     ("300000000","500000000"),("300000\n","500000\n")])
def test_constrained(evidence,old,new):
    replace(evidence/"counters.txt",old,new)
    assert profile(evidence)["result"] == "constrained"


def test_slow_profile(evidence):
    replace(evidence/"events.jsonl", '"status": 200','"status": 504, "error": "processing_timeout"')
    assert profile(evidence)["result"] == "degraded"


@pytest.mark.parametrize("file,old,new", [("events.jsonl","mitbih","unknown"),("events.jsonl","429","200"),
    ("counters.txt","50000 100000","10000 100000"),("counters.txt","536870912","1073741824"),
    ("driver.exit","0","1")])
def test_reject_unverified(evidence,file,old,new):
    replace(evidence/file,old,new)
    with pytest.raises(ValueError):
        profile(evidence)


def test_oom_is_a_measurement(evidence):
    replace(evidence/"state.txt","running false 0","exited true 137")
    assert profile(evidence) == {"result":"OOM","exit":137}
