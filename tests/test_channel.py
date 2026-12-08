"""Триггеры ответов в чате канала."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from aiogram.types import Chat, Message, MessageEntity, User

from hryukalka.config import BotConfig
from hryukalka.db import HistoryMessage
from hryukalka.tg.channel import (
    _author,
    _author_id,
    _history_without_repeats,
    _is_ignored_sender,
    _is_mention,
    _should_answer,
)


def make_message(
    *,
    text: str = "",
    caption: str = "",
    is_post: bool = False,
    username: str = "Аня",
    from_user: User | None = None,
    sender_chat: Chat | None = None,
    reply_to: Message | None = None,
    entities: list[MessageEntity] | None = None,
    caption_entities: list[MessageEntity] | None = None,
) -> Message:
    return Message(
        message_id=10,
        date=datetime.now(UTC),
        chat=Chat(id=-1001, type="supergroup"),
        from_user=(
            from_user
            if from_user is not None
            else User(id=1, is_bot=False, first_name=username)
        ),
        sender_chat=sender_chat,
        text=text or None,
        caption=caption or None,
        entities=entities,
        caption_entities=caption_entities,
        is_automatic_forward=is_post,
        reply_to_message=reply_to,
    )


def make_app(trigger: str, chance: float = 0.5) -> SimpleNamespace:
    return SimpleNamespace(config=SimpleNamespace(bot=BotConfig(trigger=trigger, chance=chance)))


def test_posts_trigger_answers_posts_and_mentions() -> None:
    app = make_app("posts")
    assert _should_answer(app, make_message(is_post=True), mention=False) is True
    assert _should_answer(app, make_message(text="привет"), mention=False) is False
    assert _should_answer(app, make_message(text="@bot привет"), mention=True) is True


def test_mentions_trigger_ignores_plain_posts() -> None:
    app = make_app("mentions")
    assert _should_answer(app, make_message(is_post=True), mention=False) is False
    assert _should_answer(app, make_message(), mention=True) is True


def test_all_trigger_answers_every_message() -> None:
    app = make_app("all")
    assert _should_answer(app, make_message(), mention=False) is True


def test_random_trigger_uses_chance(monkeypatch) -> None:  # noqa: ANN001
    app = make_app("random", chance=0.3)
    monkeypatch.setattr("hryukalka.tg.channel.random.random", lambda: 0.1)
    assert _should_answer(app, make_message(is_post=True), mention=False) is True
    monkeypatch.setattr("hryukalka.tg.channel.random.random", lambda: 0.9)
    assert _should_answer(app, make_message(is_post=True), mention=False) is False


def test_mention_by_username_and_reply() -> None:
    bot = SimpleNamespace(id=99)
    assert _is_mention(make_message(text="@neiro_bot как дела?"), bot, "neiro_bot") is True
    assert _is_mention(make_message(text="просто текст"), bot, "neiro_bot") is False

    bot_message = Message(
        message_id=9,
        date=datetime.now(UTC),
        chat=Chat(id=-1001, type="supergroup"),
        from_user=User(id=99, is_bot=True, first_name="Бот"),
        text="ответ",
    )
    assert _is_mention(make_message(reply_to=bot_message), bot, "neiro_bot") is True


def test_author_prefers_sender_chat() -> None:
    channel = Chat(id=-1002, type="channel", title="Мой канал", username="mychannel")
    message = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=-1001, type="supergroup"),
        sender_chat=channel,
        text="пост",
    )
    assert _author(message) == "Мой канал"
    assert _author(make_message(username="Аня")) == "Аня"


def test_author_id_prefers_sender_chat() -> None:
    channel = Chat(id=-1002, type="channel", title="Канал")
    message = make_message(
        text="комментарий",
        sender_chat=channel,
        from_user=User(id=136817688, is_bot=True, first_name="Channel"),
    )
    assert _author_id(message) == -1002
    assert _author_id(make_message()) == 1


def test_ignored_sender_allows_channel_and_anonymous_messages() -> None:
    assert _is_ignored_sender(make_message(text="привет")) is False

    other_bot = User(id=42, is_bot=True, first_name="Другой бот")
    assert _is_ignored_sender(make_message(from_user=other_bot, text="спам")) is True

    channel = Chat(id=-1002, type="channel", title="Канал")
    channel_sender = User(id=136817688, is_bot=True, first_name="Channel")
    assert (
        _is_ignored_sender(
            make_message(
                text="комментарий от канала",
                from_user=channel_sender,
                sender_chat=channel,
            )
        )
        is False
    )

    group = Chat(id=-1001, type="supergroup", title="Группа")
    anonymous = User(id=1087968824, is_bot=True, first_name="Group")
    assert (
        _is_ignored_sender(
            make_message(
                text="анонимный админ",
                from_user=anonymous,
                sender_chat=group,
            )
        )
        is False
    )


def test_mention_by_entity() -> None:
    bot = SimpleNamespace(id=99)

    mention = make_message(
        text="@neiro_bot привет",
        entities=[MessageEntity(type="mention", offset=0, length=len("@neiro_bot"))],
    )
    assert _is_mention(mention, bot, "neiro_bot") is True

    text_mention = make_message(
        text="Бот привет",
        entities=[
            MessageEntity(
                type="text_mention",
                offset=0,
                length=3,
                user=User(id=99, is_bot=True, first_name="Бот"),
            )
        ],
    )
    assert _is_mention(text_mention, bot, "neiro_bot") is True

    caption = make_message(
        caption="@neiro_bot смотри",
        caption_entities=[
            MessageEntity(type="mention", offset=0, length=len("@neiro_bot"))
        ],
    )
    assert _is_mention(caption, bot, "neiro_bot") is True


def test_history_drops_repeated_exchange() -> None:
    history = [
        HistoryMessage(role="user", author="Аня", text="В этот день умер гитарист"),
        HistoryMessage(role="assistant", author="bot", text="Первый ответ"),
        HistoryMessage(role="user", author="Боря", text="другая тема"),
        HistoryMessage(role="assistant", author="bot", text="Другой ответ"),
    ]
    filtered = _history_without_repeats(history, "в этот день умер гитарист")
    assert [item.text for item in filtered] == ["другая тема", "Другой ответ"]


def test_history_keeps_unrelated_messages() -> None:
    history = [HistoryMessage(role="user", author="Аня", text="привет")]
    assert _history_without_repeats(history, "совсем другой текст") == history
