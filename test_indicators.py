import pandas as pd

from indicators import ema, ema_slope, atr, donchian, adx


def test_ema_matches_hand_calculation():
    prices = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0])
    result = ema(prices, span=3)  # alpha = 2/(3+1) = 0.5
    expected = [10.0, 10.5, 11.25, 12.125, 13.0625]
    for got, want in zip(result, expected):
        assert abs(got - want) < 1e-9


def test_ema_slope_matches_hand_calculation():
    prices = pd.Series([10.0, 11.0, 12.0, 13.0, 14.0])
    result = ema_slope(prices, span=3, lookback=2)
    assert pd.isna(result.iloc[0])
    assert pd.isna(result.iloc[1])
    assert abs(result.iloc[3] - 1.625) < 1e-9
    assert abs(result.iloc[4] - 1.8125) < 1e-9


def test_atr_matches_hand_calculation():
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    close = pd.Series([9.0, 11.0, 12.0, 13.5, 14.0])
    result = atr(high, low, close, period=3)
    expected = [2.0, 2.3333333, 2.0555556, 2.0370370, 2.0246914]
    for got, want in zip(result, expected):
        assert abs(got - want) < 1e-5


def test_donchian_matches_hand_calculation():
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    upper, lower = donchian(high, low, period=3)

    assert pd.isna(upper.iloc[0]) and pd.isna(upper.iloc[1])
    assert upper.iloc[2] == 12.5
    assert upper.iloc[3] == 14.0
    assert upper.iloc[4] == 15.0

    assert pd.isna(lower.iloc[0]) and pd.isna(lower.iloc[1])
    assert lower.iloc[2] == 8.0
    assert lower.iloc[3] == 9.0
    assert lower.iloc[4] == 11.5


def test_adx_matches_hand_calculation():
    # Same H/L/C series as the ATR test — a clean, monotonic uptrend so
    # -DM is zero throughout and ADX should trend toward 100.
    high = pd.Series([10.0, 12.0, 12.5, 14.0, 15.0])
    low = pd.Series([8.0, 9.0, 11.5, 12.0, 13.0])
    close = pd.Series([9.0, 11.0, 12.0, 13.5, 14.0])
    result = adx(high, low, close, period=3)

    assert pd.isna(result.iloc[0])
    for i in range(1, 5):
        assert abs(result.iloc[i] - 100.0) < 1e-6


if __name__ == "__main__":
    test_ema_matches_hand_calculation()
    test_ema_slope_matches_hand_calculation()
    test_atr_matches_hand_calculation()
    test_donchian_matches_hand_calculation()
    test_adx_matches_hand_calculation()
    print("All indicator tests passed.")
