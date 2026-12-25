"""A SKU key selects records. The full model and registered names corroborate it."""
from unicodedata import normalize


def key(value: object) -> str:
    if not isinstance(value, str):
        return ""
    name = normalize("NFKC", value).strip().casefold()
    return "" if name in {"-", "未知", "null"} else name


def same(left: object, right: object) -> bool:
    return bool(key(left)) and key(left) == key(right)


def registered(brand: str, row: dict) -> bool:
    """Sub-brand evidence belongs to this row only. Never infer global aliases."""
    return any(same(brand, row.get(k)) for k in ("brand_name", "sub_brand_name"))
