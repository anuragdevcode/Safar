"""Shared pytest fixtures.

Production defaults to ``AUTH_REQUIRED=true``; existing non-auth functional
tests run with ``AUTH_REQUIRED=false`` unless explicitly overridden, while
``tests/test_auth.py`` exercises the full enforced auth flow.
"""

import pytest


@pytest.fixture(autouse=True)
def _default_auth_off_for_legacy_tests(monkeypatch, request):
    if "test_auth.py" in str(request.node.fspath):
        return
    monkeypatch.setenv("AUTH_REQUIRED", "false")
