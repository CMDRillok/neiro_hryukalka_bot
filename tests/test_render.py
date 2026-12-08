"""Очистка ответа от фирменных восклицаний «На!», «Ha!», «Ха!»."""

from __future__ import annotations

from hryukalka.render import strip_interjections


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
