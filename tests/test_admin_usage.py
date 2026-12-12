"""15.0: usage sharing only with consent, admin-only dashboard, continent from the
time zone (no IP lookup), and the JARVIS Spark Lite servers' status under JARVIS's
own name. Nothing here touches the real server or GitHub."""

from __future__ import annotations

import pytest

from jarvis import account, geo, spark
from tests.test_account import FakeSupabase, device, sign_up  # noqa: F401


def test_usage_is_off_by_default_and_nothing_is_recorded(device):
    server = FakeSupabase()
    acct, _ = sign_up(server, device)                        # did not tick the box
    assert acct.share_usage is False
    assert acct.log_usage(5) is False
    assert getattr(server, "usage", []) == []


def test_ticking_the_box_at_sign_up_records_minutes_and_continent_only(device, monkeypatch):
    monkeypatch.setattr(geo, "continent", lambda: "Europe")
    server = FakeSupabase()
    acct = device("pc", server)
    acct.start_sign_up("ada@example.com")
    acct.confirm_code("123456")
    acct.create_password("Correct-Horse-9", share_usage=True)
    assert server.profiles["user-1"]["share_usage"] is True
    assert acct.log_usage(5) is True
    record = server.usage[0]
    assert record["minutes"] == 5 and record["continent"] == "Europe" and record["platform"] == "windows"
    assert set(record) == {"user", "minutes", "continent", "platform", "version"}   # nothing else is sent


def test_the_choice_can_be_changed_later_and_survives_a_password_reset(device, monkeypatch):
    monkeypatch.setattr(geo, "continent", lambda: "Asia")
    server = FakeSupabase()
    acct, recovery = sign_up(server, device)
    acct.set_share_usage(True)
    assert acct.log_usage(5)
    acct.set_share_usage(False)
    assert not acct.log_usage(5) and len(server.usage) == 1
    acct.set_share_usage(True)
    other = device("phone", server)
    other.start_reset("ada@example.com")
    other.confirm_code("123456")
    other.finish_reset(recovery, "New-Password-22")
    assert server.profiles["user-1"]["share_usage"] is True and other.share_usage is True


def test_only_admins_see_the_dashboard(device):
    server = FakeSupabase()
    acct, _ = sign_up(server, device)
    assert acct.is_admin() is False
    with pytest.raises(account.AccountError):
        acct.admin_usage()
    server.admins = {"user-1"}
    assert acct.is_admin() is True and "accounts" in acct.admin_usage()


@pytest.mark.parametrize("zone, continent", [
    ("Europe/Istanbul", "Europe"), ("Asia/Tokyo", "Asia"), ("Africa/Cairo", "Africa"),
    ("America/New_York", "North America"), ("America/Sao_Paulo", "South America"),
    ("America/Argentina/Buenos_Aires", "South America"), ("Australia/Sydney", "Oceania"),
    ("Pacific/Auckland", "Oceania"), ("Atlantic/Canary", "Europe"), ("Etc/UTC", "Unknown"), ("", "Unknown"),
])
def test_continent_from_the_time_zone(zone, continent):
    assert geo.continent_of(zone) == continent
    assert continent in geo.CONTINENTS


def test_this_pc_gives_a_real_continent():
    assert geo.continent() in geo.CONTINENTS


SAMPLE = {
    "status": {"indicator": "none", "description": "All Systems Operational"},
    "scheduled_maintenances": [
        {"name": "Platform Management Maintenance", "status": "scheduled", "incident_updates": [
            {"body": "We will perform scheduled maintenance on our platform management systems on Tuesday 15th "
                     "December, 14:15 to 15:15 UTC. Supabase dashboard may be slow."}]},
        {"name": "Scheduled Maintenance for Shared Pooler in ca-central-1", "status": "scheduled",
         "incident_updates": [{"body": "Shared Pooler (Supavisor) in ca-central-1 on Wednesday."}]},
        {"name": "Maintenance in ap-northeast-1", "status": "in_progress",
         "incident_updates": [{"body": "Work on Supabase Auth in ap-northeast-1 now."}]},
        {"name": "Old one", "status": "completed", "incident_updates": []},
    ],
}


def test_server_status_keeps_our_region_and_platform_wide_work_only():
    info = spark.summarise(SAMPLE)
    titles = [m["title"] for m in info["maintenance"]]
    assert info["ok"] is True and info["headline"] == "running normally"
    assert titles == ["Platform Management Maintenance", "Maintenance in ap-northeast-1"]   # not Canada's
    assert info["maintenance"][1]["now"] is True


def test_server_status_is_said_as_jarvis_spark_lite():
    text = spark.describe(spark.summarise(SAMPLE))
    assert text.startswith("JARVIS Spark Lite servers: ✓ running normally")
    assert "supabase" not in text.lower() and "supavisor" not in text.lower()


def test_server_status_offline_never_raises():
    spark._cache.clear()
    info = spark.status(fetch=lambda: (_ for _ in ()).throw(OSError("offline")))
    assert info["ok"] is None and "unavailable" in info["headline"]


def test_download_counts_add_up_the_exe_files_only():
    from ui.adminui import github_downloads

    rows = github_downloads(fetch=lambda: [
        {"tag_name": "v14.21.76", "published_at": "2026-12-04T00:00:00Z", "assets": [
            {"name": "JARVIS.exe", "download_count": 40}, {"name": "JARVIS-Setup.exe", "download_count": 12},
            {"name": "update.json", "download_count": 900}]},
    ])
    assert rows == [{"tag": "v14.21.76", "downloads": 52, "date": "2026-12-04"}]


from tests.test_gui import _display_available, app  # noqa: E402,F401


@pytest.mark.skipif(not _display_available(), reason="no display")
def test_the_admin_dashboard_draws(app, monkeypatch):
    from ui.adminui import AdminWindow
    from ui.app import COLORS

    class FakeAcct:
        def admin_usage(self, days):
            return {"accounts": 3, "sharing": 2, "hours": 7.5,
                    "by_continent": [{"continent": "Europe", "hours": 6.0, "users": 2}],
                    "by_platform": [{"platform": "windows", "hours": 7.5}],
                    "users": [{"email": "ada@example.com", "hours": 6.0, "continent": "Europe",
                               "last_day": "2026-12-12"}],
                    "daily": [{"day": "2026-12-12", "users": 2, "hours": 3.0}]}

    window = AdminWindow(app, COLORS, FakeAcct())
    window.show({"usage": FakeAcct().admin_usage(30), "downloads": [{"tag": "v1", "downloads": 5, "date": "2026-12-01"}],
                 "servers": "JARVIS Spark Lite servers: ✓ running normally"})
    app.update()
    texts = []
    stack = [window.body]
    while stack:
        widget = stack.pop()
        stack.extend(widget.winfo_children())
        try:
            texts.append(str(widget.cget("text")))
        except Exception:
            pass
    joined = " ".join(texts)
    assert "ada@example.com" in joined and "Europe" in joined and "JARVIS Spark Lite servers" in joined
    window.destroy()
