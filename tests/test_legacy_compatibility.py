import importlib.util
import sys
from pathlib import Path


def _load_legacy_server():
    path = Path(__file__).resolve().parents[1] / "server.py"
    spec = importlib.util.spec_from_file_location("pc_music_legacy_server", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


compatibility_server = _load_legacy_server()


def test_legacy_main_wrapper_keeps_launch_and_music_loop_exports() -> None:
    path = Path(__file__).resolve().parents[1] / "main.py"
    spec = importlib.util.spec_from_file_location("pc_music_legacy_main", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    assert callable(module.main)
    assert callable(module.music_loop)


def test_legacy_server_exports_and_two_argument_startup_are_preserved(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        compatibility_server,
        "_run_server",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    engine = object()
    composer = object()

    compatibility_server.run_server(engine, composer)

    assert compatibility_server.app.state.engine is engine
    assert compatibility_server.app.state.composer is composer
    assert len(calls) == 1
    assert calls[0][0][:2] == (engine, composer)
    assert calls[0][1]["app"] is compatibility_server.app
