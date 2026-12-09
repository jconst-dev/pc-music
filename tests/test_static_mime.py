"""Dashboard ES modules must be served as JavaScript on every platform.

On Windows ``mimetypes`` reads the registry, where ``.js`` is often
``text/plain``; browsers then refuse ``<script type="module">`` and the whole
dashboard stays inert.
"""

import mimetypes

import hardware_pulse.api.server  # noqa: F401  (registers the types on import)


def test_web_asset_types_are_pinned_even_if_the_registry_says_text_plain():
    mimetypes.add_type("text/plain", ".js")  # simulate the Windows registry mapping
    import importlib

    importlib.reload(hardware_pulse.api.server)
    assert mimetypes.guess_type("main.js")[0] == "text/javascript"
    assert mimetypes.guess_type("dashboard.css")[0] == "text/css"
