"""Reads from many threads at once, as the API and MCP worker pools do (panel review B1: one shared connection
gave 500s and 'project not found' for a project that exists under 8 parallel readers)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from amber_site import services as S


def test_parallel_reads_never_fail_or_lose_rows(app):
    calls = [lambda: S.map_state("alpha-l3"), lambda: S.list_open_flags("alpha-l3", None, None),
             lambda: S.list_actions("alpha-l3", "draft")]
    expected = [call() for call in calls]  # one quiet pass, for comparison

    def run(i: int):
        return i % 3, calls[i % 3]()

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(run, range(150)))
    for k, env in results:
        assert env["result"] == expected[k]["result"]
