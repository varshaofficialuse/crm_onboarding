from rapidfuzz import fuzz


def fuzzy_match(a: str, b: str, threshold: int = 80) -> bool:
    return fuzz.token_sort_ratio(a or "", b or "") >= threshold
