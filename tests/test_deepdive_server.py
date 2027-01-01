"""17.0: Deep Dive's rules live on the server. Here the files are read; the SQL itself is run against both real
databases in a transaction that undoes itself whenever it changes."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sql() -> str:
    return re.sub(r"\s+", " ", (ROOT / "supabase" / "deepdive.sql").read_text(encoding="utf-8"))


def ts() -> str:
    return (ROOT / "supabase" / "functions" / "jarvis25" / "index.ts").read_text(encoding="utf-8")


def test_only_pro_and_the_limit_is_two():
    assert "v_tier in ('pro', 'admin')" in sql() and "v_limit constant integer := 2" in sql()


def test_two_at_once_cannot_pass_the_limit():
    assert "pg_advisory_xact_lock" in sql()


def test_nobody_calls_the_counters_or_reads_the_table_directly():
    for name in ("deepdive_take(uuid, uuid, text)", "deepdive_refund(uuid, uuid, text)"):
        assert f"revoke all on function public.{name} from public, anon, authenticated" in sql()
        assert f"grant execute on function public.{name} to service_role" in sql()
    assert "enable row level security" in sql()
    assert "revoke all on public.deep_dives from anon, authenticated" in sql()


def test_deleting_the_account_deletes_its_dives():
    assert "references auth.users (id) on delete cascade" in sql()


def test_the_function_sets_short_answers():
    assert "plan: 300" in ts() and "report: 1200" in ts()


def test_a_dive_has_its_own_counter_and_a_failed_step_is_given_back():
    code = ts()
    assert "deepdive_take" in code and "deepdive_refund" in code
    dive = code[code.index("async function deepDive"):code.index("Deno.serve")]
    assert "beta_take" not in dive and "beta_refund" not in dive


def test_the_words_people_see():
    assert "Deep Dive is for JARVIS Pro accounts." in ts()
    assert "You've used your 2 Deep Dives today." in ts()
    shown = re.findall(r'message: "([^"]*)"', ts())
    assert shown and not [m for m in shown if "supabase" in m.lower()]
