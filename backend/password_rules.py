"""Password rules shared by the web application and the server console tool."""

PASSWORD_MIN_LEN = 8
WEAK_PASSWORDS = {"admin123", "password", "password1", "12345678", "123456789", "qwerty123", "casino123"}
HINT = f"En az {PASSWORD_MIN_LEN} karakter; en az bir harf ve bir rakam."


def problem(pw: str, username: str = "") -> str | None:
    """Why a new password is not acceptable, or None."""
    pw = pw or ""
    if len(pw) < PASSWORD_MIN_LEN:
        return f"Şifre en az {PASSWORD_MIN_LEN} karakter olmalı"
    if not any(c.isalpha() for c in pw) or not any(c.isdigit() for c in pw):
        return "Şifre en az bir harf ve bir rakam içermeli"
    if pw.lower() in WEAK_PASSWORDS or (username and username.lower() in pw.lower()):
        return "Bu şifre çok kolay tahmin edilir, başka bir şifre seçin"
    return None
