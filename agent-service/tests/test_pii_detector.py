"""The deterministic PII layer: what it must catch, and what it must leave alone."""

from __future__ import annotations

import random

import pytest

from app.services.pii_detector import (
    detect,
    mask,
    verhoeff_check_digit,
    verhoeff_valid,
)

# A Verhoeff-valid, obviously fake Aadhaar-format number, built at import.
_BODY = "23456789012"
AADHAAR = _BODY + verhoeff_check_digit(_BODY)


def found(text: str) -> list[tuple[str, str]]:
    return [(d.category, d.text) for d in detect(text)]


def test_verhoeff_known_vector():
    # The textbook example: 236 gets check digit 3.
    assert verhoeff_check_digit("236") == "3"
    assert verhoeff_valid("2363")
    assert not verhoeff_valid("2364")


def test_verhoeff_round_trip_on_many_numbers():
    # One example is not enough: a wrong inverse table passed it once.
    rng = random.Random(0)
    for _ in range(10_000):
        body = "".join(str(rng.randint(0, 9)) for _ in range(11))
        number = body + verhoeff_check_digit(body)
        assert verhoeff_valid(number), number
        # Any single-digit change breaks it.
        wrong = number[:-1] + str((int(number[-1]) + 1) % 10)
        assert not verhoeff_valid(wrong), wrong


@pytest.mark.parametrize(
    "text",
    [AADHAAR, f"{AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}", f"{AADHAAR[:4]}-{AADHAAR[4:8]}-{AADHAAR[8:]}"],
)
def test_aadhaar_in_any_grouping(text):
    assert found(f"Aadhaar: {text}.") == [("ID_NUMBER", text)]


def test_a_12_digit_number_with_a_bad_checksum_is_not_an_aadhaar():
    wrong = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)

    assert found(f"Reference {wrong} for the grant.") == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("PAN ABCPK1234D was shown.", "ABCPK1234D"),
        ("Voter ID KAR1234567 checked.", "KAR1234567"),
    ],
)
def test_pan_and_voter_id(text, value):
    assert found(text) == [("ID_NUMBER", value)]


def test_pan_needs_a_valid_holder_type_letter():
    # 4th letter X is not a PAN holder type.
    assert found("Code ABCXK1234D in the file.") == []


@pytest.mark.parametrize(
    "phone",
    ["98450 12345", "+91 98450 12345", "+91-9845012345", "9845012345", "09845012345", "080-2345 6789"],
)
def test_phone_numbers(phone):
    assert found(f"Call {phone} after 5pm.") == [("PHONE", phone)]


def test_email():
    assert found("Write to ramesh.g87@mail.example.in today.") == [
        ("EMAIL", "ramesh.g87@mail.example.in")
    ]


@pytest.mark.parametrize(
    "case",
    ["FIR No. 123/2025", "FIR 45/24", "fir no: 7/2023", "O.S. No. 45/2024", "Crl.P. 1234/2023", "Case No. 88/2022"],
)
def test_case_and_fir_numbers(case):
    assert found(f"Filed as {case} last year.") == [("CASE_NUMBER", case)]


@pytest.mark.parametrize(
    ("text", "dob"),
    [
        ("DOB: 12/03/1987.", "12/03/1987"),
        ("She was born on 4 March 1990.", "4 March 1990"),
        ("Date of birth 21-11-2001.", "21-11-2001"),
        ("born March 5, 1985 in the taluk", "March 5, 1985"),
    ],
)
def test_dates_of_birth_need_context(text, dob):
    assert found(text) == [("DATE_OF_BIRTH", dob)]


@pytest.mark.parametrize("age", ["34-year-old", "aged 61"])
def test_exact_ages(age):
    assert found(f"A {age} widow came to the camp.") == [("DATE_OF_BIRTH", age)]


@pytest.mark.parametrize(
    "text",
    [
        "The camp was held on 4 March 2025 at the Haveri DLSA office.",  # event date
        "KSLSA and the Taluk Legal Services Committee ran 12 camps in 2024.",
        "The member secretary and a panel advocate met 140 people.",
        "Compensation of Rs. 2,50,000 was awarded by the Lok Adalat.",
        "A three-year programme in Kolar and Chikkaballapur districts.",
        "Helpline 15100 was publicised.",
    ],
)
def test_institutions_event_dates_and_amounts_are_left_alone(text):
    assert found(text) == []


def test_mask_replaces_each_detection_with_its_placeholder():
    text = f"Ravi (98450 12345, Aadhaar {AADHAAR}) filed FIR No. 9/2025."

    assert mask(text, detect(text)) == (
        "Ravi ([REDACTED: PHONE], Aadhaar [REDACTED: ID_NUMBER]) filed [REDACTED: CASE_NUMBER]."
    )


def test_masked_text_has_nothing_left_to_detect():
    text = f"Call 98450 12345 or mail a@b.example.in; Aadhaar {AADHAAR}; DOB 01/01/1990."

    assert detect(mask(text, detect(text))) == []
