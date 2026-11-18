"""Server disk / CPU / memory watch and the autopilot's self-protection."""
import asyncio
from collections import namedtuple

import pytest

from app import autopilot, db, monitor, notify, server_health

Usage = namedtuple("Usage", "total used free")
GB = 1024 ** 3


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A fake server whose disk, CPU and memory the test controls."""
    monkeypatch.setenv("SEO_BOT_DB", str(tmp_path / "h.db"))
    for name in ("SERVER_DISK_WARN_GB", "SERVER_DISK_STOP_MB", "SERVER_CPU_WARN_PCT", "SERVER_MEM_WARN_PCT"):
        monkeypatch.delenv(name, raising=False)
    db.init()
    state = {"free_gb": 30.0, "cpu": 12.0, "mem": 60.0}
    monkeypatch.setattr(server_health.shutil, "disk_usage",
                        lambda path: Usage(45 * GB, 45 * GB - int(state["free_gb"] * GB), int(state["free_gb"] * GB)))
    monkeypatch.setattr(server_health, "_cpu_pct", lambda: state["cpu"])
    monkeypatch.setattr(server_health, "_mem_available_pct", lambda: state["mem"])
    sent = []
    monkeypatch.setattr(notify, "send_email", lambda subject, body: sent.append((subject, body)) or True)
    return state, sent


def watch():
    return asyncio.run(monitor.run(website=False))


def test_healthy_server(machine):
    state, sent = machine
    results = watch()["results"]
    assert set(results) == {"server_disk", "server_cpu", "server_memory"}
    assert all(ok for ok, _ in results.values()) and sent == []


def test_disk_below_1gb_sends_reminder_email(machine):
    state, sent = machine
    watch()
    state["free_gb"] = 0.8
    results = watch()["results"]
    assert results["server_disk"] == (False, "Disk almost full: 0.8 GB free of 45.0 GB.")
    assert len(sent) == 1 and "Server disk space" in sent[0][0]
    watch()  # 10 minutes later: no repeat email
    assert len(sent) == 1
    state["free_gb"] = 5
    watch()
    assert len(sent) == 2 and sent[1][0].startswith("✅")


def test_full_disk_stops_autopilot(machine, monkeypatch):
    state, sent = machine
    state["free_gb"] = 0.1  # ~100 MB
    assert "FULL" in watch()["results"]["server_disk"][1]
    monkeypatch.setenv("SEO_BOT_SITE", "https://www.example.com")

    async def must_not_crawl(*a, **k):
        raise AssertionError("autopilot must not run on a full disk")

    monkeypatch.setattr(autopilot, "crawl", must_not_crawl)
    run_id = asyncio.run(autopilot.run("apply", odoo=object()))
    run = db.get_run(run_id)
    assert run["status"] == "skipped" and "disk is full" in run["summary"]


@pytest.mark.parametrize("key,value,check,word", [
    ("cpu", 97.0, "server_cpu", "OVERLOADED"),
    ("mem", 4.0, "server_memory", "LOW memory"),
])
def test_cpu_and_memory_alerts_postpone_autopilot(machine, monkeypatch, key, value, check, word):
    state, sent = machine
    state[key] = value
    ok, detail = watch()["results"][check]
    assert not ok and word in detail and len(sent) == 1
    reason = server_health.autopilot_blocker()
    assert reason and "postponed" in reason


def test_thresholds_are_configurable(machine, monkeypatch):
    state, sent = machine
    state["free_gb"] = 1.5
    assert watch()["results"]["server_disk"][0] is True
    monkeypatch.setenv("SERVER_DISK_WARN_GB", "2")
    assert watch()["results"]["server_disk"][0] is False


def test_reads_this_machine():
    h = server_health.read()
    assert h.disk_total_gb > 0 and h.disk_free_gb >= 0
    assert h.cpu_pct is None or h.cpu_pct >= 0
    assert h.mem_available_pct is None or 0 <= h.mem_available_pct <= 100
