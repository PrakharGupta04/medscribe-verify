import pytest
from backend.app.services.normalization_service import is_hindi_or_hinglish


def test_hinglish_detection_negative_english_phrases():
    # English sentences containing words that were false positive keywords
    assert not is_hindi_or_hinglish("Please excuse me sir")
    assert not is_hindi_or_hinglish("my pet has a sore leg")
    assert not is_hindi_or_hinglish("He had dinner with me")
    assert not is_hindi_or_hinglish("Can you hear me clearly")
    assert not is_hindi_or_hinglish("The doctor will see you now")


def test_hinglish_detection_positive_hinglish_phrases():
    # True Hinglish phrases with >= 2 strong markers
    assert is_hindi_or_hinglish("Mujhe bukhar hai")
    assert is_hindi_or_hinglish("Sar dard ho raha hai")
    assert is_hindi_or_hinglish("Bahut ulti aur chakkar aa raha hai")
    assert is_hindi_or_hinglish("Dawai lene ke baad bhi pet me dard hai")
