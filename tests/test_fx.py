import pytest

from pipeline_shared import fx


def test_cny_to_gbp():
    assert fx.to_gbp(28.50, "CNY") == pytest.approx(3.135)


def test_gbp_identity():
    assert fx.to_gbp(10, "GBP") == 10


def test_unknown_currency():
    with pytest.raises(ValueError):
        fx.to_gbp(1, "XYZ")
