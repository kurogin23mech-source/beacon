import os
import subprocess
import sys

import pytest


def test_guard_runs_before_grpc_is_imported():
    import conftest

    assert conftest._GRPC_IMPORTED_BEFORE_GUARD is False


def test_grpc_fork_support_is_disabled_for_the_suite():
    assert os.environ.get("GRPC_ENABLE_FORK_SUPPORT") == "0"


def test_grpc_fork_support_propagates_to_subprocess_children():
    r = subprocess.run(
        [sys.executable, "-c",
         "import os; print(os.environ.get('GRPC_ENABLE_FORK_SUPPORT'))"],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "0"


def test_real_firestore_client_is_refused():
    firestore = pytest.importorskip("google.cloud.firestore")
    with pytest.raises(AssertionError) as ei:
        firestore.Client()
    assert "firestore.Client()" in str(ei.value)


@pytest.mark.allow_real_firestore
def test_opt_in_marker_lifts_the_firestore_guard():
    firestore = pytest.importorskip("google.cloud.firestore")
    assert getattr(firestore.Client, "__name__", "") != "_refuse"


def test_real_firestore_async_client_is_also_refused():
    firestore = pytest.importorskip("google.cloud.firestore")
    if not hasattr(firestore, "AsyncClient"):
        pytest.skip("この版の google-cloud-firestore に AsyncClient が無い")
    with pytest.raises(AssertionError):
        firestore.AsyncClient()
