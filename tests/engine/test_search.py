import pytest

from dataset_reader.base_reader import Query
from engine.base_client import search
from engine.base_client.search import BaseSearcher


class Clock:
    def __init__(self):
        self.now = 0.0

    def perf_counter(self):
        return self.now

    def sleep(self, delay):
        self.now += delay


class TimedSearcher(BaseSearcher):
    @classmethod
    def init_client(cls, host, distance, connection_params, search_params):
        pass

    @classmethod
    def search_one(cls, query, top):
        search.time.sleep(query.vector[0])
        return [(1, 1.0)]


def run_search(monkeypatch, durations, **params):
    monkeypatch.setattr(search, "time", Clock())
    queries = (Query([duration], None, None, [1]) for duration in durations)
    return TimedSearcher("localhost", {}, params).search_all("cosine", queries)


def test_paced_search_includes_time_waiting_behind_a_stalled_query(monkeypatch):
    results = run_search(monkeypatch, [0.75, 0.125, 0.125, 0.125], target_qps=4)

    assert results["latencies"] == (0.75, 0.625, 0.5, 0.375)
    assert results["mean_service_time"] == pytest.approx(0.28125)
    assert results["mean_wait_time"] == pytest.approx(0.28125)
    assert results["p95_time"] == pytest.approx(0.73125)
    assert results["mean_precisions"] == 1.0


def test_paced_search_waits_until_the_next_scheduled_arrival(monkeypatch):
    results = run_search(monkeypatch, [0.125, 0.125, 0.125], target_qps=4)

    assert results["latencies"] == (0.125, 0.125, 0.125)
    assert results["mean_wait_time"] == 0.0
    assert results["total_time"] == 0.625


def test_unpaced_search_keeps_service_only_latencies(monkeypatch):
    results = run_search(monkeypatch, [0.75, 0.125, 0.125, 0.125])

    assert results["latencies"] == (0.75, 0.125, 0.125, 0.125)
    assert results["p95_time"] == pytest.approx(0.65625)
    assert "mean_wait_time" not in results


@pytest.mark.parametrize("target_qps", [0, -1, float("nan"), float("inf"), "4", True])
def test_paced_search_rejects_invalid_arrival_rates(monkeypatch, target_qps):
    with pytest.raises(ValueError, match="target_qps must be a positive finite number"):
        run_search(monkeypatch, [0.125], target_qps=target_qps)
