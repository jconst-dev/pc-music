from hardware_pulse.api.server import create_app
from hardware_pulse.config import AppConfig


def test_api_defaults_to_loopback() -> None:
    app = create_app(config=AppConfig())

    assert app.state.config.host == "127.0.0.1"
    assert app.state.config.port == 8321
    assert app.state.monitor._nvml is None
