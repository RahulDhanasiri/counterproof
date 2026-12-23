from importlib import metadata

import gainproof


def test_package_is_installed_under_its_name() -> None:
    assert gainproof.__name__ == "gainproof"
    assert metadata.version("gainproof") == "0.0.0"
