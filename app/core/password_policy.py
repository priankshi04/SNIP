"""
Single password policy used by sign-up, invitation acceptance and both
password-reset flows.

Rules: at least 12 characters, upper + lower case, a number, a symbol,
not the same as / containing the e-mail, name or company, and not in the
(small, built-in) breached-password list.
"""
import re

from fastapi import HTTPException, status

MIN_LENGTH = 12
MAX_BYTES = 72  # bcrypt limit

# Tiny stand-in for a real breached-password corpus (e.g. HIBP k-anonymity API).
# Compared case-insensitively against the password with symbols/digits stripped
# as well as the raw value.
BREACHED_PASSWORDS = {
    "password1234", "password12345", "passw0rd1234", "qwertyuiop12",
    "qwerty123456", "123456789012", "1234567890ab", "iloveyou1234",
    "letmein12345", "welcome12345", "administrator", "changeme1234",
    "p@ssw0rd1234", "p@ssword1234", "abc123456789", "snip12345678",
}


def password_problems(
    password: str,
    *,
    email: str | None = None,
    full_name: str | None = None,
    company: str | None = None,
) -> list[str]:
    problems: list[str] = []

    if len(password) < MIN_LENGTH:
        problems.append(f"Password must be at least {MIN_LENGTH} characters long.")
    if len(password.encode("utf-8")) > MAX_BYTES:
        problems.append("Password cannot exceed 72 bytes.")
    if not re.search(r"[A-Z]", password) or not re.search(r"[a-z]", password):
        problems.append("Password must contain upper and lower case letters.")
    if not re.search(r"\d", password):
        problems.append("Password must contain a number.")
    if not re.search(r"[^A-Za-z0-9]", password):
        problems.append("Password must contain a symbol.")

    lowered = password.casefold()

    if email:
        email_l = email.casefold()
        local = email_l.split("@", 1)[0]
        if lowered == email_l or (len(local) >= 3 and local in lowered):
            problems.append("Password cannot contain your email address.")

    if full_name:
        for part in re.split(r"\s+", full_name.casefold()):
            if len(part) >= 3 and part in lowered:
                problems.append("Password cannot contain your name.")
                break

    if company:
        comp = re.sub(r"\s+", "", company.casefold())
        if len(comp) >= 3 and comp in re.sub(r"\s+", "", lowered):
            problems.append("Password cannot contain your company name.")

    if lowered in BREACHED_PASSWORDS:
        problems.append("This password appears in a list of breached passwords.")

    return problems


def enforce_password_policy(
    password: str,
    *,
    email: str | None = None,
    full_name: str | None = None,
    company: str | None = None,
) -> None:
    problems = password_problems(
        password, email=email, full_name=full_name, company=company
    )
    if problems:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=" ".join(problems),
        )
