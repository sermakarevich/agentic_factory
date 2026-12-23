"""What holds for every test of the runner."""

import pytest

from temporal_agentic_factory.settings.load import settings

NOWHERE = "127.0.0.1:1"  # a port nothing listens on


@pytest.fixture(autouse=True)
def no_live_temporal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The machine's own Temporal out of reach: a command under test that
    should have been refused fails to connect instead of starting a real,
    paid job. Workflow tests start a server of their own and never read this."""
    monkeypatch.setattr(settings.temporal, "address", NOWHERE)
