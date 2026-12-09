"""股票池過濾(backend.sources._is_equity):放行一般股票與 ETF(00 開頭),排除權證、特別股等非標的。"""
import pytest

from backend.sources import _is_equity


@pytest.mark.parametrize("code", ["2330", "6488", "0050", "0056", "00878", "00940", "006208", "00679B", "00937B"])
def test_stocks_and_etfs_are_kept(code):
    assert _is_equity(code)


@pytest.mark.parametrize("code", ["030001", "03001P", "2882A", "A1234", "", "123", "12345", "7000000", "0050X1"])
def test_warrants_preferred_and_junk_are_dropped(code):
    assert not _is_equity(code)
