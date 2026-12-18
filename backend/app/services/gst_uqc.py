"""GST Unit Quantity Codes (UQC) — the unit list the GST portal and the e-invoice IRP accept.

A line's free-text UOM ("Kg", "Nos", "Pair") is mapped to a UQC; an unknown unit becomes
``OTH``. Shared by the GSTR-1 HSN summary and the e-invoice/e-way-bill payloads so both
report the same unit. Services (SAC 99xx) carry no quantity: UQC ``NA``, qty 0.
"""

# The portal's UQC master (code → meaning). A UOM already spelled as one of these is kept.
VALID_UQC = frozenset(
    {
        "BAG", "BAL", "BDL", "BKL", "BOU", "BOX", "BTL", "BUN", "CAN", "CBM", "CCM", "CMS",
        "CTN", "DOZ", "DRM", "GGK", "GMS", "GRS", "GYD", "KGS", "KLR", "KME", "LTR", "MLT",
        "MTR", "MTS", "NOS", "OTH", "PAC", "PCS", "PRS", "QTL", "ROL", "SET", "SQF", "SQM",
        "SQY", "TBS", "TGM", "THD", "TON", "TUB", "UGS", "UNT", "YDS",
    }
)

_ALIASES = {
    "no": "NOS", "nos": "NOS", "number": "NOS", "numbers": "NOS",
    "unit": "UNT", "units": "UNT",
    "pc": "PCS", "pcs": "PCS", "piece": "PCS", "pieces": "PCS",
    "kg": "KGS", "kgs": "KGS", "kilogram": "KGS", "kilograms": "KGS",
    "g": "GMS", "gm": "GMS", "gms": "GMS", "gram": "GMS", "grams": "GMS",
    "l": "LTR", "ltr": "LTR", "litre": "LTR", "liter": "LTR", "litres": "LTR", "liters": "LTR",
    "ml": "MLT", "millilitre": "MLT", "milliliter": "MLT",
    "m": "MTR", "mtr": "MTR", "meter": "MTR", "metre": "MTR", "meters": "MTR", "metres": "MTR",
    "cm": "CMS", "km": "KME",
    "box": "BOX", "boxes": "BOX", "set": "SET", "sets": "SET",
    "pair": "PRS", "pairs": "PRS", "dozen": "DOZ", "doz": "DOZ",
    "ton": "TON", "tons": "TON", "tonne": "MTS", "tonnes": "MTS", "mt": "MTS",
    "quintal": "QTL", "qtl": "QTL",
    "sqm": "SQM", "sq m": "SQM", "sq. m": "SQM", "sqft": "SQF", "sq ft": "SQF", "sqf": "SQF",
    "roll": "ROL", "rolls": "ROL", "bag": "BAG", "bags": "BAG",
    "bottle": "BTL", "bottles": "BTL", "can": "CAN", "cans": "CAN",
    "carton": "CTN", "cartons": "CTN", "ctn": "CTN", "pack": "PAC", "packet": "PAC", "packs": "PAC",
    "bundle": "BDL", "bundles": "BDL", "drum": "DRM", "drums": "DRM", "tube": "TUB",
}


def uqc_for(uom: str | None) -> str:
    """Map a free-text UOM to a portal UQC; ``OTH`` when it isn't recognised."""
    raw = (uom or "").strip()
    if not raw:
        return "OTH"
    if raw.upper() in VALID_UQC:
        return raw.upper()
    return _ALIASES.get(raw.lower(), "OTH")


def is_service(hsn: str | None) -> bool:
    """SAC codes (services) start with 99."""
    return (hsn or "").strip().startswith("99")
