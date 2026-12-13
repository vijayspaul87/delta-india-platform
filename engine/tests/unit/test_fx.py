"""Rupee display: Indian digit grouping and the "≈ ₹" text."""

from decimal import Decimal as D

from engine.common.fx import indian_digits, inr


def test_indian_digits() -> None:
    cases = {
        0: "0",
        999: "999",
        1000: "1,000",
        99999: "99,999",
        100000: "1,00,000",
        1234567: "12,34,567",
        -1234567: "-12,34,567",
        12345678901: "12,34,56,78,901",
    }
    for n, text in cases.items():
        assert indian_digits(n) == text


def test_inr_text() -> None:
    assert inr("70", D("83.5"), signed=True) == "≈ +₹5,845"
    assert inr(D("-12.3"), D(84)) == "≈ -₹1,033"
    assert inr("10250", D("85.2")) == "≈ ₹8,73,300"
    assert inr("0", D(85), signed=True) == "≈ ₹0"
    assert inr("70", None) == "" and inr(None, D(85)) == ""
