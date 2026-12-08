import pytest


@pytest.fixture(autouse=True)
def _isolated_preferences_state(tmp_path_factory, monkeypatch):
    """Never let a test read or write the user's real preferences file."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
