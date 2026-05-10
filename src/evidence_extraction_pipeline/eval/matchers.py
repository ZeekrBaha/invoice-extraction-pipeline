import re


_CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}


def exact_match(predicted: str, gold: str) -> bool:
    return predicted == gold


def invoice_id_match(predicted: str, gold: str) -> bool:
    return predicted.strip() == gold.strip()


def normalize_money(value: str) -> dict[str, float | str]:
    cleaned = value.strip()
    currency = _currency_from_symbol(cleaned) or _currency_from_code(cleaned)
    if currency is None:
        raise ValueError("money value must include a recognized currency")

    number_match = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", cleaned)
    if number_match is None:
        raise ValueError("money value must include an amount")

    amount = float(number_match.group(0).replace(",", ""))
    return {"amount": amount, "currency": currency}


def money_match(predicted: str, gold: str, *, tolerance: float = 0.005) -> bool:
    try:
        predicted_money = normalize_money(predicted)
        gold_money = normalize_money(gold)
    except ValueError:
        return False

    return (
        predicted_money["currency"] == gold_money["currency"]
        and abs(float(predicted_money["amount"]) - float(gold_money["amount"])) <= tolerance
    )


def _currency_from_symbol(value: str) -> str | None:
    for symbol, currency in _CURRENCY_SYMBOLS.items():
        if symbol in value:
            return currency
    return None


def _currency_from_code(value: str) -> str | None:
    match = re.search(r"\b[A-Z]{3}\b", value)
    return match.group(0) if match else None
