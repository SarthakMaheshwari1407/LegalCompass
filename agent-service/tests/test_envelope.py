"""Envelope encryption of extracted text."""

from __future__ import annotations

import dataclasses

import pytest

from app.services import envelope
from app.services.envelope import EnvelopeError, decrypt_text, encrypt_text, generate_master_key

ROW = "3f0c2b9e-0000-4000-8000-000000000001"
OTHER_ROW = "3f0c2b9e-0000-4000-8000-000000000002"
TEXT = "Ramesh called from 98450 12345 about the land dispute. ಕನ್ನಡ ಪಠ್ಯ."


def test_round_trip_including_non_ascii():
    assert decrypt_text(encrypt_text(TEXT, ROW), ROW) == TEXT


def test_the_stored_value_reveals_nothing():
    stored = encrypt_text(TEXT, ROW)

    assert stored.startswith("enc:v1:test-1:")
    assert "Ramesh" not in stored and "98450" not in stored


def test_same_text_encrypts_differently_every_time():
    # A fresh data key and nonce per value: equal plaintexts don't show up
    # as equal ciphertexts in the database.
    assert encrypt_text(TEXT, ROW) != encrypt_text(TEXT, ROW)


def test_a_value_copied_to_another_row_does_not_decrypt():
    stored = encrypt_text(TEXT, ROW)

    with pytest.raises(EnvelopeError, match="wrong row"):
        decrypt_text(stored, OTHER_ROW)


@pytest.mark.parametrize("part", [2, 3, 4])  # key id, wrapped key, ciphertext
def test_any_edit_to_the_stored_value_is_detected(part):
    pieces = encrypt_text(TEXT, ROW).split(":")
    piece = pieces[part]
    pieces[part] = piece[:-2] + ("AA" if piece[-2:] != "AA" else "BB")

    with pytest.raises(EnvelopeError):
        decrypt_text(":".join(pieces), ROW)


def test_a_different_master_key_cannot_decrypt(monkeypatch):
    stored = encrypt_text(TEXT, ROW)
    other = dataclasses.replace(envelope.settings, extracted_text_master_key=generate_master_key())
    monkeypatch.setattr(envelope, "settings", other)

    with pytest.raises(EnvelopeError):
        decrypt_text(stored, ROW)


def test_a_value_from_an_unknown_master_key_is_refused(monkeypatch):
    stored = encrypt_text(TEXT, ROW)
    rotated = dataclasses.replace(envelope.settings, extracted_text_key_id="test-2")
    monkeypatch.setattr(envelope, "settings", rotated)

    with pytest.raises(EnvelopeError, match="'test-1'"):
        decrypt_text(stored, ROW)


def test_a_missing_master_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(
        envelope, "settings", dataclasses.replace(envelope.settings, extracted_text_master_key=None)
    )

    with pytest.raises(EnvelopeError, match="EXTRACTED_TEXT_MASTER_KEY"):
        encrypt_text(TEXT, ROW)


def test_plaintext_is_not_mistaken_for_an_envelope():
    with pytest.raises(EnvelopeError, match="not an encrypted envelope"):
        decrypt_text("just some text", ROW)
