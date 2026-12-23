import adapters
import examples


def test_top_level_packages_are_importable_from_tests() -> None:
    assert adapters.__doc__ and examples.__doc__
