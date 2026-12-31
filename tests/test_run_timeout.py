import subprocess
import sys
import textwrap
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_fake_experiment(experiment_body: str) -> subprocess.CompletedProcess:
    experiment_body = textwrap.indent(textwrap.dedent(experiment_body).strip(), " " * 8)
    script = textwrap.dedent("""
        import time

        import run

        class FakeDatasetConfig:
            type = "dense"
            name = "fake-dataset"

        class FakeDataset:
            def __init__(self, config):
                self.config = FakeDatasetConfig()

            def download(self):
                pass

        class FakeClient:
            name = "fake-client"
            sparse_vector_support = True

            def run_experiment(self, *args, **kwargs):
        BODY

            def delete_client(self):
                print("client deleted", flush=True)

        class FakeClientFactory:
            def __init__(self, host):
                pass

            def build_client(self, config):
                return FakeClient()

        run.read_engine_configs = lambda: {"fake-engine": {"name": "fake-engine"}}
        run.read_dataset_config = lambda: {"fake-dataset": {"name": "fake-dataset"}}
        run.Dataset = FakeDataset
        run.ClientFactory = FakeClientFactory

        run.run(
            engines=["*"],
            datasets=["*"],
            host="localhost",
            skip_upload=False,
            skip_search=False,
            skip_if_exists=False,
            exit_on_error=True,
            timeout=0.2,
            skip_configure=False,
        )
        print("run returned", flush=True)
        """).replace("BODY", experiment_body)
    try:
        return subprocess.run(
            [sys.executable, "-c", script],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("run.py did not exit within 15 seconds") from exc


def test_timeout_exits_promptly_without_waiting_for_stuck_worker():
    start = time.monotonic()
    proc = _run_fake_experiment("""
        print("worker started", flush=True)
        time.sleep(30)
        """)
    elapsed = time.monotonic() - start

    assert proc.returncode == 2
    assert "worker started" in proc.stdout
    assert "Timed out fake-engine - fake-dataset, exceeded 0.2 seconds" in proc.stdout
    assert "run returned" not in proc.stdout
    assert elapsed < 10


def test_successful_experiment_returns_and_deletes_client():
    proc = _run_fake_experiment('print("experiment ran", flush=True)')

    assert proc.returncode == 0, proc.stderr
    assert "experiment ran" in proc.stdout
    assert "client deleted" in proc.stdout
    assert "run returned" in proc.stdout


def test_experiment_exception_is_propagated():
    proc = _run_fake_experiment('raise ValueError("boom")')

    assert proc.returncode == 1
    assert "Experiment fake-engine - fake-dataset interrupted" in proc.stdout
    assert "ValueError: boom" in proc.stderr
