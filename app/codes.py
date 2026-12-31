"""Barcode handling: normalising retail codes and reading GS1 2D codes."""
import re
from dataclasses import dataclass
from datetime import date
from calendar import monthrange

CONTROL = {"GRANARY-IN": "in", "GRANARY-OUT": "out", "GRANARY-UNDO": "undo"}


def check_digit(body: str) -> str:
    """GS1 mod-10 check digit for a code given without its last digit."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return str(-total % 10)


def valid_gtin(code: str) -> bool:
    return code.isdigit() and len(code) in (8, 12, 13, 14) and check_digit(code[:-1]) == code[-1]


def expand_upce(code: str) -> str | None:
    """Expand an 8-digit UPC-E (small cans and packets) to UPC-A, or None."""
    if len(code) != 8 or not code.isdigit() or code[0] not in "01":
        return None
    n, d, last = code[0], code[1:7], code[6]
    if last in "012":
        body = d[:2] + last + "0000" + d[2:5]
    elif last == "3":
        body = d[:3] + "00000" + d[3:5]
    elif last == "4":
        body = d[:4] + "00000" + d[4]
    else:
        body = d[:5] + "0000" + last
    full = n + body + code[7]
    return full if valid_gtin(full) else None


def normalise(code: str) -> str:
    """One canonical form per product, so UPC-A, EAN-13 and GTIN-14 spellings match."""
    code = code.strip()
    if not code.isdigit():
        return code.upper()
    if len(code) == 14 and code[0] == "0":
        code = code[1:]
    if len(code) == 13 and code[0] == "0":
        code = code[1:]
    return expand_upce(code) or code


@dataclass
class Scan:
    code: str
    due_on: str | None = None


def _gs1_date(s: str) -> str | None:
    """YYMMDD; day 00 means the end of the month."""
    try:
        year, month, day = 2000 + int(s[:2]), int(s[2:4]), int(s[4:6])
        return date(year, month, day or monthrange(year, month)[1]).isoformat()
    except ValueError:
        return None


def parse(raw: str) -> Scan:
    """Read whatever the scanner sent.

    GS1 DataMatrix/QR codes (common on medicine) can hold the expiration date.
    Ordinary UPC barcodes never do.
    """
    s = re.sub(r"^\](?:d2|Q3|C1|e0)", "", raw.strip().strip("\x1d"))
    gtin = due = best = None
    rest = s
    if re.match(r"01\d{14}", s) and valid_gtin(s[2:16]) and len(s) > 16:
        while rest:
            ai = rest[:2]
            if ai == "01" and re.match(r"\d{14}", rest[2:]):
                gtin, rest = rest[2:16], rest[16:]
            elif ai in ("11", "13", "15", "17") and re.match(r"\d{6}", rest[2:]):
                value = _gs1_date(rest[2:8])
                due = value if ai == "17" else due
                best = value if ai == "15" else best
                rest = rest[8:]
            elif ai in ("10", "21") and "\x1d" in rest:
                rest = rest.split("\x1d", 1)[1]
            else:
                break  # last field, or one we don't need
            rest = rest.lstrip("\x1d")
    if gtin:
        return Scan(normalise(gtin), due or best)
    return Scan(normalise(s))
