from unittest.mock import Mock

import pytest

from benchmark.dataset import Dataset
from engine.base_client.client import BaseClient


@pytest.mark.parametrize(
    ("existing_ids", "missing_ids"),
    [
        ([0, 0], [1]),
        ([0, 10], [1]),
        ([0, 0, 1], []),
        ([0, 1], []),
        ([1], [0]),
    ],
)
def test_skip_if_exists_checks_each_search_id(
    monkeypatch, tmp_path, existing_ids, missing_ids
):
    monkeypatch.setattr("engine.base_client.client.RESULTS_DIR", tmp_path)
    for second, search_id in enumerate(existing_ids):
        name = f"example-data-search-{search_id}-2026-01-01-00-00-{second:02}.json"
        (tmp_path / name).write_text("{}")

    dataset = Dataset({"name": "data", "type": "jsonl", "path": "data"})
    configurator = Mock(collection_params={})
    configurator.execution_params.return_value = {}
    uploader = Mock(upload_params={})
    uploader.upload.return_value = {}
    searchers = [Mock(search_params={}) for _ in range(2)]
    for searcher in searchers:
        searcher.search_all.return_value = {}
    client = BaseClient("example", "test", configurator, uploader, searchers)

    client.run_experiment(dataset, skip_if_exists=True)

    assert configurator.configure.called == bool(missing_ids)
    assert uploader.upload.called == bool(missing_ids)
    assert [i for i, s in enumerate(searchers) if s.search_all.called] == missing_ids
