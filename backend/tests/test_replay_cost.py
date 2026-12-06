"""Replay spends nothing, so replies say so (panel review N7).

Before: a replayed call was logged with what its recorded live call cost, and every envelope summed it into cost_usd,
so an offline demo reported money spent. Now cost_usd is what was spent (live calls only); the recorded cost stays
visible in run_info and the cost summary, labelled as recorded."""

from __future__ import annotations

from amber_site import services as S
from amber_site.db import now_iso, tx


def _run_with_calls(app, run_id: str) -> None:
    with app.lock, tx(app.conn):
        app.conn.execute("INSERT INTO runs(id, project_id, trigger, status, started_at) VALUES (?, 'alpha-l3', 'test', 'done', ?)",
                         (run_id, now_iso()))
        for model, cost, cached in (("gpt-recorded", 0.004, 1), ("gpt-live", 0.001, 0)):
            app.conn.execute("INSERT INTO model_calls(run_id, provider, model, purpose, cost_usd, cached, created_at) "
                             "VALUES (?, 'openai', ?, 'test', ?, ?, ?)", (run_id, model, cost, cached, now_iso()))


def test_envelope_counts_only_what_was_spent(app):
    _run_with_calls(app, "RUN-T1")
    env = S.envelope(app, {}, confidence=1.0, needs_human=False, reason=None, sources=[], t0=0.0, run_ids=["RUN-T1"])
    assert env["cost_usd"] == 0.001 and set(env["models"]) == {"gpt-recorded", "gpt-live"}


def test_run_info_and_cost_summary_label_the_recorded_cost(app):
    _run_with_calls(app, "RUN-T1")
    info = S.run_info("RUN-T1")["result"]
    assert (info["total_cost_usd"], info["recorded_cost_usd"]) == (0.001, 0.004)
    summary = S.cost_summary("alpha-l3")["result"]
    assert (summary["spent_usd"], summary["recorded_usd"]) == (0.001, 0.004)
    assert summary["replay_note"].startswith("1 of these model calls was served from recorded responses (replay)")


def test_no_replay_no_note(app):
    assert S.cost_summary("alpha-l3")["result"]["replay_note"] is None
