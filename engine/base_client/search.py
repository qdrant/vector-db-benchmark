import functools
import time
from contextlib import nullcontext
from multiprocessing import get_context
from threading import Event
from typing import Callable, Iterable, List, Optional, Tuple

import numpy as np
import tqdm

from dataset_reader.base_reader import Query
from engine.base_client.utils import picklable_errors

DEFAULT_TOP = 10


def _schedule_queries(
    queries: Iterable[Query],
    started_at: float,
    target_qps: float,
    wait: Callable[[float], Optional[bool]],
) -> Iterable[Tuple[Query, float]]:
    for index, query in enumerate(queries):
        # Keep arrival times independent of worker progress and scheduler delays.
        scheduled_at = started_at + index / target_qps
        delay = scheduled_at - time.perf_counter()
        if delay > 0 and wait(delay):
            return
        yield query, scheduled_at


class BaseSearcher:
    MP_CONTEXT = None

    def __init__(self, host, connection_params, search_params):
        self.host = host
        self.connection_params = connection_params
        self.search_params = search_params

    @classmethod
    def init_client(
        cls, host: str, distance, connection_params: dict, search_params: dict
    ):
        raise NotImplementedError()

    @classmethod
    def get_mp_start_method(cls):
        return None

    @classmethod
    def search_one(cls, query: Query, top: Optional[int]) -> List[Tuple[int, float]]:
        raise NotImplementedError()

    @classmethod
    @picklable_errors
    def _search_one(
        cls,
        query: Query,
        top: Optional[int] = None,
        scheduled_at: Optional[float] = None,
    ):
        if top is None:
            top = (
                len(query.expected_result)
                if query.expected_result is not None and len(query.expected_result) > 0
                else DEFAULT_TOP
            )

        start = time.perf_counter()
        search_res = cls.search_one(query, top)
        end = time.perf_counter()

        precision = 1.0
        if query.expected_result:
            ids = set(x[0] for x in search_res)
            precision = len(ids.intersection(query.expected_result[:top])) / top

        service_time = end - start
        if scheduled_at is None:
            return precision, service_time
        return precision, service_time, max(0.0, start - scheduled_at)

    @classmethod
    def _search_scheduled_one(cls, scheduled_query: Tuple[Query, float], top):
        query, scheduled_at = scheduled_query
        return cls._search_one(query, top, scheduled_at)

    def search_all(
        self,
        distance,
        queries: Iterable[Query],
    ):
        parallel = self.search_params.get("parallel", 1)
        top = self.search_params.get("top", None)
        target_qps = self.search_params.get("target_qps")
        if target_qps is not None and (
            isinstance(target_qps, bool)
            or not isinstance(target_qps, (int, float))
            or not 0 < target_qps < float("inf")
        ):
            raise ValueError("target_qps must be a positive finite number")
        queries = [q for q in queries]  # Preload query vectors into memory

        # setup_search may require initialized client
        self.init_client(
            self.host, distance, self.connection_params, self.search_params
        )
        self.setup_search()

        if parallel == 1:
            pool_context = nullcontext()
        else:
            ctx = get_context(self.get_mp_start_method())
            pool_context = ctx.Pool(
                processes=parallel,
                initializer=self.__class__.init_client,
                initargs=(
                    self.host,
                    distance,
                    self.connection_params,
                    self.search_params,
                ),
            )

        stop_pacing = Event()
        try:
            with pool_context as pool:
                if pool is not None:
                    time.sleep(15)  # Wait for all processes to start
                start = time.perf_counter()
                if target_qps is None:
                    search_one = functools.partial(self.__class__._search_one, top=top)
                    workload = tqdm.tqdm(queries)
                else:
                    search_one = functools.partial(
                        self.__class__._search_scheduled_one, top=top
                    )
                    wait = time.sleep if pool is None else stop_pacing.wait
                    workload = tqdm.tqdm(
                        _schedule_queries(queries, start, target_qps, wait),
                        total=len(queries),
                    )
                if pool is None:
                    measurements = list(map(search_one, workload))
                else:
                    try:
                        measurements = list(pool.imap_unordered(search_one, workload))
                    finally:
                        # Pool shutdown waits for the feeder thread, so wake it
                        # if it is waiting for an arrival when a worker fails.
                        stop_pacing.set()
            total_time = time.perf_counter() - start
        finally:
            self.__class__.delete_client()

        precisions, service_times, *wait_times = zip(*measurements)
        latency_breakdown = {}
        if target_qps is None:
            latencies = service_times
        else:
            (query_waits,) = wait_times
            latencies = tuple(
                service_time + wait_time
                for service_time, wait_time in zip(service_times, query_waits)
            )
            latency_breakdown = {
                "mean_service_time": np.mean(service_times),
                "mean_wait_time": np.mean(query_waits),
            }

        return {
            "total_time": total_time,
            "mean_time": np.mean(latencies),
            "mean_precisions": np.mean(precisions),
            "std_time": np.std(latencies),
            "min_time": np.min(latencies),
            "max_time": np.max(latencies),
            "rps": len(latencies) / total_time,
            "p95_time": np.percentile(latencies, 95),
            "p99_time": np.percentile(latencies, 99),
            "precisions": precisions,
            "latencies": latencies,
            **latency_breakdown,
        }

    def setup_search(self):
        pass

    def post_search(self):
        pass

    @classmethod
    def delete_client(cls):
        pass
