# Frozen copy used only by evaluation scripts. Do not edit.
import re
DEVANAGARI_REGEX = re.compile(r"[\u0900-\u097F]")
HINGLISH_KEYWORDS = {
    "hai", "hain", "mujhe", "mera", "meri", "mere", "ko", "se", "me", "mein",
    "bukhar", "dard", "gale", "sar", "sir", "pet", "ulti", "chakkar", "khansi",
    "dawai", "le", "raha", "rahi", "tha", "thi", "bahut", "thoda", "kam",
    "din", "hafte", "kuch", "nahi", "hota", "hoti", "pehle", "baad", "pe"
}


def is_hindi_or_hinglish(text: str) -> bool:
    if not text:
        return False
    if DEVANAGARI_REGEX.search(text):
        return True
    # Check lowercase tokens for Hinglish indicators
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    matches = tokens.intersection(HINGLISH_KEYWORDS)
    return len(matches) >= 1
