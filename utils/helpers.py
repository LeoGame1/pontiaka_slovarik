import html
import re
import unicodedata


def clean_text(value) -> str:
    """Убирает лишние пробелы, приводит Unicode к единому виду (NFC)."""
    text = unicodedata.normalize("NFC", str(value))
    return re.sub(r"\s+", " ", text).strip()


def normalize_russian(value) -> str:
    """Ключ для поиска: без регистра, без различия е/ё и без знаков препинания.

    «Как дела?», «как дела» и « КАК  ДЕЛА! » дают один и тот же ключ."""
    text = clean_text(value).casefold().replace("ё", "е")
    text = "".join(ch for ch in text if ch.isalnum() or ch.isspace() or ch == "-")
    return re.sub(r"\s+", " ", text).strip(" -")


def pontic_key(value) -> str:
    """Ключ сравнения понтийских слов: без регистра (σ и ς считаются одной буквой)."""
    return clean_text(value).casefold()


def pontic_loose_key(value) -> str:
    """Ключ «без ударений»: слова, отличающиеся только знаками ударения, считаются похожими."""
    decomposed = unicodedata.normalize("NFD", clean_text(value))
    stripped = "".join(ch for ch in decomposed if unicodedata.combining(ch) == 0)
    return unicodedata.normalize("NFC", stripped).casefold()


_ENDINGS = sorted(
    {
        "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими", "ать", "ять", "еть", "ить",
        "ует", "ают", "яют", "ешь", "ишь", "ов", "ев", "ей", "ом", "ем", "ам", "ям", "ах",
        "ях", "ый", "ий", "ой", "ая", "яя", "ое", "ее", "ые", "ие", "ую", "юю", "ых", "их",
        "ть", "ся", "ы", "и", "а", "я", "о", "е", "у", "ю", "ь", "й",
    },
    key=len,
    reverse=True,
)


def russian_stem(word: str, min_stem: int = 3) -> str:
    """Осторожно отсекает окончание. Основа не короче min_stem букв,
    чтобы не искажать значение коротких слов."""
    word = normalize_russian(word)
    if " " in word:
        return word
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= min_stem:
            return word[: -len(ending)]
    return word


def esc(value) -> str:
    """Экранирует символы <, >, & — чтобы текст не сломал HTML-разметку сообщения."""
    return html.escape(str(value), quote=False)


def format_entries(entries) -> str:
    blocks = []
    for e in entries:
        lines = [
            f"🇷🇺 Русский: <b>{esc(e.russian)}</b>",
            f"🇬🇷 Понтийский: <b>{esc(e.pontic)}</b>",
            f"🔊 Произношение: <b>{esc(e.transcription)}</b>",
        ]
        if e.note:
            lines.append(f"📝 {esc(e.note)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


_ALLOWED_PUNCT = set(" -–—'’ʼ᾽΄·,.;()/…?!")


def _is_greek(ch: str) -> bool:
    cp = ord(ch)
    return 0x0370 <= cp <= 0x03FF or 0x1F00 <= cp <= 0x1FFF


def check_pontic_text(text: str) -> list[str]:
    """Возвращает символы, которых не должно быть в понтийском слове."""
    bad = []
    for ch in text:
        if _is_greek(ch) or unicodedata.combining(ch) != 0 or ch in _ALLOWED_PUNCT:
            continue
        if ch not in bad:
            bad.append(ch)
    return bad


def page_count(total: int, size: int) -> int:
    return max(1, (total + size - 1) // size)

_LATIN_LOOKALIKES = str.maketrans("abezhikmnoptyx", "αβεζηικμνορτυχ")


def pontic_search_key(value) -> str:
    """Ключ поиска по понтийскому слову: без регистра и ударений, латинские двойники греческих
    букв (Z, o, p...) приравниваются к греческим."""
    return pontic_loose_key(value).translate(_LATIN_LOOKALIKES)


def looks_pontic(text: str) -> bool:
    """Запрос похож на понтийское слово: в нём есть греческие (или латинские) буквы."""
    for ch in text:
        if not ch.isalpha():
            continue
        if _is_greek(ch):
            return True
        try:
            if unicodedata.name(ch).startswith("LATIN"):
                return True
        except ValueError:
            pass
    return False