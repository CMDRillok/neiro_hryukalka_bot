"""Очистка ответа от фирменных восклицаний «На!», «Ha!», «Ха!»."""

from __future__ import annotations

from hryukalka.render import strip_asides, strip_interjections


def test_strips_interjections() -> None:
    assert strip_interjections("Ник Менза. Ha!") == "Ник Менза."
    assert strip_interjections("На! Слушай сюда.") == "Слушай сюда."
    assert strip_interjections("Ха! Это факт.") == "Это факт."
    assert strip_interjections("Слушай сюда — Ha! это рифф.") == "Слушай сюда — это рифф."


def test_collapses_spaces_and_empty_quotes() -> None:
    assert strip_interjections("Это  Ha!  факт.") == "Это факт."
    assert strip_interjections("«Ha!» Слушай.") == "Слушай."
    assert strip_interjections("Ha!") == ""


def test_keeps_similar_words() -> None:
    assert strip_interjections("Хаха! Наука!") == "Хаха! Наука!"
    assert strip_interjections("Это не «На», а предлог.") == "Это не «На», а предлог."


def test_keeps_code_indentation() -> None:
    text = "```python\ndef f():\n    return 1\n```"
    assert strip_interjections(text) == text
    assert strip_asides(text) == text


def test_strips_ps_asides() -> None:
    assert strip_asides("Текст ответа.\n*(P.S. Это не рифф.)*") == "Текст ответа."
    assert strip_asides("Ответ.\nP.S. Ещё шутка.") == "Ответ."
    assert strip_asides("Ответ. (P.S. в скобках)") == "Ответ."
    assert strip_asides("Ответ.\nPS: заметка") == "Ответ."
    assert strip_asides("Обычный текст без приписок.") == "Обычный текст без приписок."
