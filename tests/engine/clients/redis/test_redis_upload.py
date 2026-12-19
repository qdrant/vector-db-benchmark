from struct import pack
from unittest.mock import Mock

from redis import Redis
from redis.client import Pipeline

from dataset_reader.base_reader import Record
from engine.clients.redis.upload import RedisUploader


def test_upload_batch_pipelines_hsets(monkeypatch):
    client = Redis()
    client.execute_command = Mock()
    monkeypatch.setattr(RedisUploader, "client", client)
    batches = []

    def capture_batch(pipeline):
        assert pipeline.transaction is False
        batches.append([args for args, _ in pipeline.command_stack])

    monkeypatch.setattr(Pipeline, "execute", capture_batch)
    RedisUploader.upload_batch(
        [
            Record(7, [1.0, -2.0], None, {"labels": ["a", "b"]}),
            Record(42, [0.5, 3.0], None, {"count": 5}),
        ]
    )

    client.execute_command.assert_not_called()
    assert batches == [
        [
            ("HSET", "7", "vector", pack("2f", 1.0, -2.0), "labels", "a;b"),
            ("HSET", "42", "vector", pack("2f", 0.5, 3.0), "count", 5),
        ]
    ]
