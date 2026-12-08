"""A tax identifier stored under a key this environment does not hold must not
break every query that loads its row (it took down every organization list in
production). The column reads as empty; decrypt_identifier itself still raises
for code that must know (the re-hash job)."""
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app.modules.tax import identifier_crypto as ic


def _foreign_ciphertext():
    return ic.PREFIX + Fernet(Fernet.generate_key()).encrypt(b"GB123456789").decode("ascii")


def test_column_reads_undecryptable_value_as_empty_and_logs_without_the_value(caplog):
    stored = _foreign_ciphertext()
    with caplog.at_level("ERROR", logger="app.tax.identifier_crypto"):
        assert ic.EncryptedIdentifier().process_result_value(stored, None) is None
    assert "cannot be decrypted" in caplog.text
    assert stored not in caplog.text and "GB123456789" not in caplog.text


def test_decrypt_identifier_still_raises():
    with pytest.raises(ic.IdentifierKeyError):
        ic.decrypt_identifier(_foreign_ciphertext())


def test_readable_values_and_legacy_plaintext_are_unchanged():
    col = ic.EncryptedIdentifier()
    assert col.process_result_value(ic.encrypt_identifier("DE811907980"), None) == "DE811907980"
    assert col.process_result_value("LEGACY-PLAIN", None) == "LEGACY-PLAIN"
    assert col.process_result_value(None, None) is None


def test_previous_key_recovers_a_value_written_under_it():
    old_key = Fernet.generate_key().decode()
    with patch.object(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", old_key, create=True):
        stored = ic.encrypt_identifier("IN29ABCDE1234F1Z5")
    new_key = Fernet.generate_key().decode()
    with patch.object(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", new_key, create=True), \
            patch.object(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", "", create=True):
        assert ic.EncryptedIdentifier().process_result_value(stored, None) is None
    with patch.object(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", new_key, create=True), \
            patch.object(ic.settings, "TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS", old_key, create=True):
        assert ic.EncryptedIdentifier().process_result_value(stored, None) == "IN29ABCDE1234F1Z5"
