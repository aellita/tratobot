"""Tests for widget_cache module."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest

from src.bot.widget_cache import (
    clear_all,
    clear_child_msg,
    clear_photo_msg,
    clear_widget_msg,
    get_card_for_child,
    get_child_budget,
    get_child_msg,
    get_photo_msg,
    get_widget_msg,
    send_or_update_photo,
    set_child_msg,
    set_photo_msg,
    set_widget_msg,
)


@pytest.fixture(autouse=True)
def _clean_cache():
    clear_all(123, 456)
    yield
    clear_all(123, 456)


class TestWidgetCache:
    """Tests for widget message cache."""

    def test_set_and_get_widget_msg(self):
        set_widget_msg(123, 456, 789)
        assert get_widget_msg(123, 456) == 789
        assert get_widget_msg(123, 999) is None
        assert get_widget_msg(999, 456) is None

    def test_clear_widget_msg(self):
        set_widget_msg(123, 456, 789)
        clear_widget_msg(123, 456)
        assert get_widget_msg(123, 456) is None

    def test_clear_all(self):
        set_widget_msg(123, 456, 789)
        set_photo_msg(123, 456, 999)
        clear_all(123, 456)
        assert get_widget_msg(123, 456) is None
        assert get_photo_msg(123, 456) is None


class TestPhotoCache:
    """Tests for photo message cache."""

    def test_set_and_get_photo_msg(self):
        set_photo_msg(123, 456, 789)
        assert get_photo_msg(123, 456) == 789
        assert get_photo_msg(123, 999) is None
        assert get_photo_msg(999, 456) is None

    def test_clear_photo_msg(self):
        set_photo_msg(123, 456, 789)
        clear_photo_msg(123, 456)
        assert get_photo_msg(123, 456) is None


class TestSendOrUpdatePhoto:
    """Tests for send_or_update_photo function."""

    @pytest.mark.asyncio
    async def test_send_new_photo(self):
        bot = MagicMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=123))

        result = await send_or_update_photo(bot, 123, 456, b"png")

        assert result == 123
        assert get_photo_msg(123, 456) == 123
        bot.send_photo.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_send_new_photo_passes_reply_markup(self):
        bot = MagicMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=123))
        keyboard = MagicMock()

        await send_or_update_photo(bot, 123, 456, b"png", reply_markup=keyboard)

        assert bot.send_photo.await_args.kwargs["reply_markup"] is keyboard

    @pytest.mark.asyncio
    async def test_edit_existing_photo_passes_reply_markup(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(return_value=MagicMock())
        bot.send_photo = AsyncMock()
        keyboard = MagicMock()

        await send_or_update_photo(bot, 123, 456, b"png", reply_markup=keyboard)

        assert bot.edit_message_media.await_args.kwargs["reply_markup"] is keyboard

    @pytest.mark.asyncio
    async def test_edit_existing_photo(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(return_value=MagicMock())
        bot.send_photo = AsyncMock()

        result = await send_or_update_photo(bot, 123, 456, b"png")

        assert result == 789
        bot.edit_message_media.assert_awaited_once()
        bot.send_photo.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_fallback_on_message_not_found(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(
            side_effect=TelegramBadRequest(method=MagicMock(), message="message to edit not found")
        )
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))

        result = await send_or_update_photo(bot, 123, 456, b"png")

        assert result == 999
        assert get_photo_msg(123, 456) == 999
        bot.send_photo.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_fallback_on_other_bad_request(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(
            side_effect=TelegramBadRequest(method=MagicMock(), message="message can't be edited")
        )
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))

        result = await send_or_update_photo(bot, 123, 456, b"png")

        assert result == 999
        assert get_photo_msg(123, 456) == 999

    @pytest.mark.asyncio
    async def test_force_new_skips_edit(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))

        result = await send_or_update_photo(bot, 123, 456, b"png", force_new=True)

        assert result == 999
        bot.edit_message_media.assert_not_awaited()
        bot.send_photo.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_send_photo_passes_caption(self):
        from aiogram.enums import ParseMode

        bot = MagicMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=123))
        keyboard = MagicMock()

        await send_or_update_photo(
            bot, 123, 456, b"png", caption="<b>Итог</b>", reply_markup=keyboard
        )

        kwargs = bot.send_photo.await_args.kwargs
        assert kwargs["caption"] == "<b>Итог</b>"
        assert kwargs["parse_mode"] == ParseMode.HTML
        assert kwargs["reply_markup"] is keyboard

    @pytest.mark.asyncio
    async def test_edit_photo_passes_caption(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(return_value=MagicMock())
        bot.send_photo = AsyncMock()

        await send_or_update_photo(bot, 123, 456, b"png", caption="<b>Итог</b>")

        media = bot.edit_message_media.await_args.kwargs["media"]
        assert media.caption == "<b>Итог</b>"

    @pytest.mark.asyncio
    async def test_not_modified_still_updates_caption(self):
        set_photo_msg(123, 456, 789)
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(
            side_effect=TelegramBadRequest(method=MagicMock(), message="message is not modified")
        )
        bot.edit_message_caption = AsyncMock(return_value=MagicMock())

        result = await send_or_update_photo(bot, 123, 456, b"png", caption="<b>Итог</b>")

        assert result == 789
        bot.edit_message_caption.assert_awaited_once()
        assert bot.edit_message_caption.await_args.kwargs["caption"] == "<b>Итог</b>"

    @pytest.mark.asyncio
    async def test_force_new_cooldown_returns_same_photo(self):
        bot = MagicMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))

        first = await send_or_update_photo(bot, 123, 456, b"png", force_new=True)
        second = await send_or_update_photo(bot, 123, 456, b"png", force_new=True)

        assert first == 999
        assert second == 999
        bot.send_photo.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_force_new_cooldown_reapplies_caption_and_keyboard(self):
        bot = MagicMock()
        bot.send_photo = AsyncMock(return_value=MagicMock(message_id=999))
        bot.edit_message_caption = AsyncMock(return_value=MagicMock())
        keyboard = MagicMock()

        await send_or_update_photo(bot, 123, 456, b"png", force_new=True, caption="same")
        await send_or_update_photo(
            bot, 123, 456, b"png", force_new=True, caption="same", reply_markup=keyboard
        )

        bot.send_photo.assert_awaited_once()
        kwargs = bot.edit_message_caption.await_args.kwargs
        assert kwargs["message_id"] == 999
        assert kwargs["caption"] == "same"
        assert kwargs["reply_markup"] is keyboard

    @pytest.mark.asyncio
    async def test_force_new_different_caption_is_not_suppressed(self):
        bot = MagicMock()
        bot.send_photo = AsyncMock(
            side_effect=[MagicMock(message_id=999), MagicMock(message_id=1000)]
        )

        first = await send_or_update_photo(bot, 123, 456, b"png", force_new=True, caption="active")
        second = await send_or_update_photo(
            bot, 123, 456, b"png", force_new=True, caption="previous"
        )

        assert first == 999
        assert second == 1000
        assert bot.send_photo.await_count == 2

    @pytest.mark.asyncio
    async def test_explicit_message_id_is_edited(self):
        bot = MagicMock()
        bot.edit_message_media = AsyncMock(return_value=MagicMock())
        bot.send_photo = AsyncMock()

        result = await send_or_update_photo(
            bot, 123, 456, b"png", message_id=777, caption="caption"
        )

        assert result == 777
        assert bot.edit_message_media.await_args.kwargs["message_id"] == 777
        bot.send_photo.assert_not_awaited()


class TestChildMessageCache:
    def test_roundtrip(self):
        set_child_msg(456, 100, 999, "rich", budget_id=7)

        assert get_child_msg(456, 100) == (999, "rich")
        assert get_card_for_child(456, 999) == 100
        assert get_child_budget(456, 100) == 7

    def test_replacing_child_clears_reverse_link(self):
        set_child_msg(456, 100, 999, "rich")
        set_child_msg(456, 100, 1000, "plain")

        assert get_child_msg(456, 100) == (1000, "plain")
        assert get_card_for_child(456, 999) is None
        assert get_card_for_child(456, 1000) == 100

    def test_clear_child(self):
        set_child_msg(456, 100, 999, "rich")
        clear_child_msg(456, 100)

        assert get_child_msg(456, 100) is None
        assert get_card_for_child(456, 999) is None
