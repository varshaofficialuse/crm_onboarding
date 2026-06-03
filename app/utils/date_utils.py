from datetime import date


def compute_age(dob: date) -> int:
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def is_over_18(dob: date) -> bool:
    return compute_age(dob) >= 18
