import secrets


def generate_egyptian_phone(existing_numbers=()):
    existing_numbers = set(existing_numbers)
    while True:
        prefix = secrets.choice(("010", "011", "012", "015"))
        suffix = "".join(str(secrets.randbelow(10)) for _ in range(8))
        phone = prefix + suffix
        if phone not in existing_numbers:
            return phone
