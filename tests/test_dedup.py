"""Проверки защиты от повторов."""

from __future__ import annotations

from hryukalka.dedup import DedupCache, normalize_text


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_normalize_text() -> None:
    assert normalize_text("  Привет,\n МИР  ") == "привет, мир"


def test_message_id_dedup_and_expiry() -> None:
    clock = Clock()
    cache = DedupCache(60, clock)
    assert cache.seen_message(1, 10) is False
    assert cache.seen_message(1, 10) is True
    assert cache.seen_message(2, 10) is False
    clock.now = 61
    assert cache.seen_message(1, 10) is False


def test_content_dedup_is_per_author_and_chat() -> None:
    clock = Clock()
    cache = DedupCache(60, clock)
    assert cache.seen_content(1, 100, "Привет   мир") is False
    assert cache.seen_content(1, 100, "привет мир") is True
    assert cache.seen_content(1, 200, "привет мир") is False
    assert cache.seen_content(2, 100, "привет мир") is False
    clock.now = 61
    assert cache.seen_content(1, 100, "привет мир") is False


def test_empty_text_is_not_deduplicated() -> None:
    cache = DedupCache(60, Clock())
    assert cache.seen_content(1, 1, "   ") is False
    assert cache.seen_content(1, 1, "") is False


def test_zero_window_disables_dedup() -> None:
    cache = DedupCache(0, Clock())
    assert cache.seen_message(1, 1) is False
    assert cache.seen_message(1, 1) is False
    assert cache.seen_content(1, 1, "текст") is False
    assert cache.seen_content(1, 1, "текст") is False
