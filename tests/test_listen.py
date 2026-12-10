from types import SimpleNamespace

import psycopg

import listen


class FakeConnection:
    def __init__(self, batches):
        self.batches = list(batches)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        self.executed.append(sql)

    def notifies(self, timeout):
        return iter(SimpleNamespace(payload=p) for p in (self.batches.pop(0) if self.batches else []))


def test_sweeps_on_start_then_runs_notified_sources_once():
    conn = FakeConnection([["orlando", "orlando", "orange"], [], ["bogus"]])
    runs = []
    listen.serve(lambda: conn, lambda c, s: runs.append(s), ("ucf", "orlando", "orange"), clock=lambda: 0, rounds=3)
    assert conn.executed == ["LISTEN geocode"]
    assert runs == ["ucf", "orlando", "orange", "orange", "orlando"]  # startup sweep, then one run per notified source


def test_periodic_sweep():
    t = iter([0, 700, 700])  # startup sweep at 0; the next check is 700 s later
    runs = []
    listen.serve(lambda: FakeConnection([[], []]), lambda c, s: runs.append(s), ("ucf",), clock=lambda: next(t), rounds=2)
    assert runs == ["ucf", "ucf"]


def test_reconnects_after_connection_errors():
    attempts = []

    def connect():
        attempts.append(1)
        raise psycopg.OperationalError("down")

    slept = []
    listen.serve(connect, lambda c, s: None, ("ucf",), sleep=slept.append, rounds=2)
    assert len(attempts) == 2 and slept == [listen.RECONNECT_SECONDS] * 2
