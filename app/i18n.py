import json
from pathlib import Path

_TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"

LANGS = ["fr", "en", "ar"]
RTL_LANGS = {"ar"}

_cache: dict[str, dict[str, str]] = {}


def _load(lang: str) -> dict[str, str]:
    if lang not in _cache:
        path = _TRANSLATIONS_DIR / f"{lang}.json"
        _cache[lang] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return _cache[lang]


def is_rtl(lang: str) -> bool:
    return lang in RTL_LANGS


def translator(lang: str):
    lang = lang if lang in LANGS else "en"
    table = _load(lang)
    fallback = _load("en")

    def t(key: str) -> str:
        return table.get(key) or fallback.get(key) or key

    return t
