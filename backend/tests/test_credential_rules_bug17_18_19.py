"""BUG-17 / BUG-18: registration and forgot password accepted addresses that are
well formed but can't be right (s@ggmail.com, x@g.com).
BUG-19: registration accepted passwords with spaces and no minimum strength."""
import pytest
from pydantic import ValidationError

from app.modules.auth.schemas import (
    ChangePasswordRequest, ForgotPasswordRequest, LoginRequest, RegisterRequest, TokenPasswordRequest,
)

GOOD_PASSWORD = "StrongPass123!"


def _register(**over):
    return RegisterRequest(**{"organization": "TCS", "name": "Shreyas A", "email": "s@example.com",
                              "password": GOOD_PASSWORD, "intended_plan": "essentials", **over})


BAD_EMAILS = [
    ("s@ggmail.com", "Did you mean s@gmail.com?"),
    ("s@gmaill.com", "Did you mean s@gmail.com?"),
    ("s@gmial.com", "Did you mean s@gmail.com?"),
    ("s@GGmail.com", "Did you mean s@gmail.com?"),
    ("s@yahooo.com", "Did you mean s@yahoo.com?"),
    ("s@acme.con", "Did you mean s@acme.com?"),
    ("s@gmail.con", "Did you mean s@gmail.com?"),
    ("sjjsjsjsjsjsjss@g.com", "not a valid email domain"),
]


@pytest.mark.parametrize("email,expected", BAD_EMAILS)
def test_misspelled_or_impossible_domains_are_refused(email, expected):
    for build in (lambda: _register(email=email), lambda: ForgotPasswordRequest(email=email)):
        with pytest.raises(ValidationError) as exc:
            build()
        assert expected in str(exc.value)


@pytest.mark.parametrize("email", ["plain", "a@b", "a b@acme.com", "a@acme..com", "@acme.com"])
def test_malformed_addresses_are_refused(email):
    with pytest.raises(ValidationError):
        ForgotPasswordRequest(email=email)


@pytest.mark.parametrize("email", [
    "s@gmail.com", "s@mail.com", "s@ymail.com", "s@email.com", "s@x.com", "s@tcs.com", "s@apple.com",
    "first.last+tag@zoikogroup.com", "s@acme.co", "s@acme.co.uk", "s@livve.io",
])
def test_real_domains_are_accepted(email):
    assert _register(email=email).email
    assert ForgotPasswordRequest(email=email).email


def test_google_verified_signup_is_not_second_guessed():
    assert _register(email="s@ggmail.com", password=None, google_ticket="ticket").google_ticket


@pytest.mark.parametrize("password,expected", [
    ("S    11a", "can't contain spaces"), ("StrongPass 123", "can't contain spaces"),
    (" StrongPass123", "can't contain spaces"), ("Strong\tPass123", "can't contain spaces"),
    ("alllowercase1", "an uppercase letter"), ("ALLUPPER11", "a lowercase letter"), ("NoNumbersHere", "a number"),
])
def test_weak_or_spaced_new_passwords_are_refused_everywhere(password, expected):
    for build in (
        lambda: _register(password=password),
        lambda: TokenPasswordRequest(token="t", password=password),
        lambda: ChangePasswordRequest(current_password="old one", new_password=password),
    ):
        with pytest.raises(ValidationError) as exc:
            build()
        assert expected in str(exc.value)


def test_existing_accounts_can_still_sign_in():
    """The rules apply to passwords being set, never to signing in."""
    assert LoginRequest(email="s@ggmail.com", password="old pass").password == "old pass"
