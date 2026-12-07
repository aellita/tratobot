"""Tests for monthly card inline actions: categories, details, hide."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.exceptions import TelegramBadRequest

from src.bot.handlers.monthly_summary import (
    monthly_categories,
    monthly_categories_all,
    monthly_details,
    monthly_hide,
)
from src.bot.widget_cache import clear_all, get_child_msg, set_child_msg
from src.db.models.models import Budget, Category, Expense
from src.services.monthly_report import (
    build_calculation_details_rich,
    build_calculation_details_text,
    build_category_report,
    build_category_report_plain,
    get_period_dates,
)


@pytest.fixture(autouse=True)
def _clean_cache():
    clear_all(99999, 456)
    yield
    clear_all(99999, 456)


async def _add_category(
    db_session,
    budget: Budget,
    name: str,
    amounts: list[float],
) -> Category:
    period_start, _ = get_period_dates(budget)
    category = Category(telegram_id=budget.telegram_id, name=name)
    db_session.add(category)
    await db_session.commit()
    for amount in amounts:
        db_session.add(
            Expense(
                telegram_id=budget.telegram_id,
                category_id=category.id,
                amount=amount,
                description=name,
                date=period_start.replace(hour=12, minute=0, second=0, microsecond=0),
            )
        )
    await db_session.commit()
    return category


def _callback(data: str, telegram_id: int = 99999, message_id: int = 100) -> MagicMock:
    callback = MagicMock()
    callback.data = data
    callback.from_user.id = telegram_id
    callback.message.chat.id = 456
    callback.message.message_id = message_id
    callback.answer = AsyncMock()
    callback.bot.send_message = AsyncMock(return_value=MagicMock(message_id=501))
    callback.bot.edit_message_text = AsyncMock()
    callback.message.delete = AsyncMock()
    callback.message.edit_reply_markup = AsyncMock()
    return callback


def _state() -> MagicMock:
    state = MagicMock()
    state.clear = AsyncMock()
    return state


def _patch_rich_send(message_id: int = 999):
    return patch(
        "src.bot.handlers.monthly_summary.send_rich_message",
        new=AsyncMock(return_value={"message_id": message_id}),
    )


def _patch_rich_edit(result=None, error=None):
    return patch(
        "src.bot.handlers.monthly_summary.edit_rich_message_ex",
        new=AsyncMock(return_value=(result, error)),
    )


@pytest.mark.asyncio
async def test_category_table_shows_all_when_six_or_less(db_session, test_budget):
    for index in range(6):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])

    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 6
    assert collapsed is False
    assert "<table" in text
    assert "Категория" in text
    assert "Операций" in text
    assert "Сумма" in text
    assert "Категория 6" in text
    assert "Ещё" not in text
    assert "Итого" not in text


@pytest.mark.asyncio
async def test_category_table_uses_top_five_and_rest_line(db_session, test_budget):
    amounts = [8000.0, 7000.0, 6000.0, 5000.0, 4000.0, 3000.0, 2000.0, 1000.0]
    for index, amount in enumerate(amounts):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [amount])

    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 8
    assert collapsed is True
    assert "Категория 5" in text
    assert "Категория 6" not in text
    assert "Ещё" not in text
    assert "Итого" not in text
    assert text.count("  <tr>") == 6


@pytest.mark.asyncio
async def test_category_table_expanded_shows_full_list(db_session, test_budget):
    for index in range(8):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])

    text, total_count, collapsed = await build_category_report(99999, test_budget, expanded=True)

    assert total_count == 8
    assert collapsed is False
    assert "Категория 6" in text
    assert "Категория 8" in text
    assert "Ещё" not in text
    assert "Итого" not in text


@pytest.mark.asyncio
async def test_category_table_empty_period(db_session, test_budget):
    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 0
    assert collapsed is False
    assert "трат нет" in text


@pytest.mark.asyncio
async def test_category_plain_fallback_is_table_like(db_session, test_budget):
    amounts = [8000.0, 7000.0, 6000.0, 5000.0, 4000.0, 3000.0, 2000.0, 1000.0]
    for index, amount in enumerate(amounts):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [amount])

    text, total_count, collapsed = await build_category_report_plain(99999, test_budget)

    assert total_count == 8
    assert collapsed is True
    assert "<pre>" in text
    assert "Ещё" not in text
    assert "Итого" not in text
    assert "Категория 6" not in text


@pytest.mark.asyncio
async def test_calculation_details_active_uses_canon(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])

    text = await build_calculation_details_text(99999, test_budget)

    assert "💵 <b>Доход:</b> 100 000 ₽" in text
    assert "📌 <b>Обязательные:</b> 30 000 ₽" in text
    assert "💸 <b>Потрачено:</b> 500 ₽" in text
    assert "💰 <b>Остаток:</b> 69 500 ₽" in text
    assert "📅 <b>Дневной лимит:</b>" in text
    assert "🗓" in text and "из" in text and "осталось" in text


@pytest.mark.asyncio
async def test_calculation_details_rich_uses_breaks(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])

    text = await build_calculation_details_rich(99999, test_budget)

    assert "<p>" in text
    assert "<br>" in text
    assert "Остаток:" in text


@pytest.mark.asyncio
async def test_calculation_details_closed_uses_base_daily_limit(db_session):
    old_budget = Budget(
        telegram_id=99999,
        month="2020-01",
        total_income=10000.0,
        mandatory_payments=0.0,
        black_day_fund=0.0,
        period_start_day=1,
        base_daily_limit=5000.0,
    )
    db_session.add(old_budget)
    await db_session.commit()
    await _add_category(
        db_session,
        old_budget,
        "Еда",
        [7000.0],
    )

    text = await build_calculation_details_text(99999, old_budget)

    assert "💰 <b>Остаток:</b> 3 000 ₽" in text
    assert "📅 <b>Дневной лимит (базовый):</b> 5 000 ₽/день" in text
    assert "🗓 31 из 31 · осталось 0" in text


@pytest.mark.asyncio
async def test_categories_handler_sends_rich_table_and_leaves_card_untouched(
    db_session, test_budget
):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats:{test_budget.id}")

    with _patch_rich_send() as mock_send:
        await monthly_categories(callback, _state())

    callback.answer.assert_awaited_once()
    mock_send.assert_awaited_once()
    kwargs = mock_send.await_args.args
    assert "<table" in kwargs[2]
    keyboard = kwargs[3]
    buttons = keyboard.inline_keyboard[0]
    assert [button.text for button in buttons] == ["Все категории (7)", "Скрыть"]
    assert get_child_msg(456, 100) == (999, "rich")
    callback.message.edit_reply_markup.assert_not_awaited()
    callback.message.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_categories_handler_six_uses_only_hide(db_session, test_budget):
    for index in range(6):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats:{test_budget.id}")

    with _patch_rich_send() as mock_send:
        await monthly_categories(callback, _state())

    keyboard = mock_send.await_args.args[3]
    assert [button.text for button in keyboard.inline_keyboard[0]] == ["Скрыть"]


@pytest.mark.asyncio
async def test_repeat_categories_edits_the_same_child(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats:{test_budget.id}")

    with (
        _patch_rich_send() as mock_send,
        _patch_rich_edit(result={"message_id": 999}) as mock_edit,
    ):
        await monthly_categories(callback, _state())
        await monthly_categories(callback, _state())

    mock_send.assert_awaited_once()
    mock_edit.assert_awaited_once()
    assert mock_edit.await_args.args[2] == 999
    assert get_child_msg(456, 100) == (999, "rich")


@pytest.mark.asyncio
async def test_categories_all_edits_child_and_leaves_hide(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    set_child_msg(456, 100, 999, "rich")
    callback = _callback(f"mreport:cats_all:{test_budget.id}", message_id=999)

    with (
        _patch_rich_send() as mock_send,
        _patch_rich_edit(result={"message_id": 999}) as mock_edit,
    ):
        await monthly_categories_all(callback, _state())

    mock_send.assert_not_awaited()
    mock_edit.assert_awaited_once()
    assert "Категория 7" in mock_edit.await_args.args[3]
    keyboard = mock_edit.await_args.args[4]
    assert [button.text for button in keyboard.inline_keyboard[0]] == ["Скрыть"]


@pytest.mark.asyncio
async def test_categories_all_ignores_not_modified(db_session, test_budget):
    set_child_msg(456, 100, 999, "rich")
    callback = _callback(f"mreport:cats_all:{test_budget.id}", message_id=999)

    with (
        _patch_rich_send() as mock_send,
        _patch_rich_edit(error="message is not modified"),
    ):
        await monthly_categories_all(callback, _state())

    mock_send.assert_not_awaited()
    callback.bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_details_edits_open_category_child(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])
    set_child_msg(456, 100, 999, "rich")
    callback = _callback(f"mreport:details:{test_budget.id}")

    with (
        _patch_rich_send() as mock_send,
        _patch_rich_edit(result={"message_id": 999}) as mock_edit,
    ):
        await monthly_details(callback, _state())

    mock_send.assert_not_awaited()
    mock_edit.assert_awaited_once()
    assert "Детали расчета" in mock_edit.await_args.args[3]
    keyboard = mock_edit.await_args.args[4]
    assert [button.text for button in keyboard.inline_keyboard[0]] == ["Скрыть"]
    assert get_child_msg(456, 100) == (999, "rich")


@pytest.mark.asyncio
async def test_details_sends_rich_when_no_child(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])
    callback = _callback(f"mreport:details:{test_budget.id}")

    with _patch_rich_send() as mock_send:
        await monthly_details(callback, _state())

    mock_send.assert_awaited_once()
    assert "Детали расчета" in mock_send.await_args.args[2]
    assert get_child_msg(456, 100) == (999, "rich")


@pytest.mark.asyncio
async def test_categories_reject_foreign_budget(db_session, test_budget):
    callback = _callback(f"mreport:cats:{test_budget.id}", telegram_id=11111)

    with patch(
        "src.bot.handlers.monthly_summary.send_rich_message",
        new=AsyncMock(return_value=None),
    ):
        await monthly_categories(callback, _state())

    callback.answer.assert_awaited_once()
    kwargs = callback.bot.send_message.await_args.kwargs
    assert "недоступен" in kwargs["text"]
    assert [button.text for button in kwargs["reply_markup"].inline_keyboard[0]] == ["Скрыть"]


@pytest.mark.asyncio
async def test_category_table_escapes_user_category_names(db_session, test_budget):
    await _add_category(db_session, test_budget, "<b>Злой</b> & co", [100.0])

    text, _, _ = await build_category_report(99999, test_budget)

    assert "&lt;b&gt;Злой&lt;/b&gt; &amp; co" in text
    assert "<b>Злой</b>" not in text


@pytest.mark.asyncio
async def test_categories_ignore_invalid_callback_payload():
    for payload in ("mreport:cats:abc", "mreport:cats:", "mreport:cats:²"):
        callback = _callback(payload)

        await monthly_categories(callback, _state())

        callback.answer.assert_awaited_once()
        callback.bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_details_reject_foreign_budget(db_session, test_budget):
    callback = _callback(f"mreport:details:{test_budget.id}", telegram_id=11111)

    with patch(
        "src.bot.handlers.monthly_summary.send_rich_message",
        new=AsyncMock(return_value=None),
    ):
        await monthly_details(callback, _state())

    kwargs = callback.bot.send_message.await_args.kwargs
    assert "недоступен" in kwargs["text"]


@pytest.mark.asyncio
async def test_hide_clears_child_and_swallows_bad_request(test_budget):
    set_child_msg(456, 100, 999, "rich", test_budget.id)
    callback = _callback("mreport:hide", message_id=999)
    callback.message.delete = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message to delete not found")
    )

    await monthly_hide(callback)

    callback.answer.assert_awaited_once()
    callback.message.delete.assert_awaited_once()
    callback.message.edit_reply_markup.assert_awaited_once_with(reply_markup=None)
    assert get_child_msg(456, 100) is None


@pytest.mark.asyncio
async def test_hide_deletes_message_on_success(test_budget):
    set_child_msg(456, 100, 999, "rich", test_budget.id)
    callback = _callback("mreport:hide", message_id=999)

    await monthly_hide(callback)

    callback.answer.assert_awaited_once()
    callback.message.delete.assert_awaited_once()
    callback.message.edit_reply_markup.assert_not_awaited()
    assert get_child_msg(456, 100) is None


@pytest.mark.asyncio
async def test_monthly_keyboard_is_auto_tracked():
    from datetime import datetime

    from aiogram.types import Chat, InlineKeyboardButton, InlineKeyboardMarkup, Message

    from src.bot.middleware import AutoTrackOutgoingMiddleware, _last_keyboard

    _last_keyboard.pop(456, None)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="По категориям", callback_data="mreport:cats:1"),
                InlineKeyboardButton(text="Детали расчета", callback_data="mreport:details:1"),
            ]
        ]
    )
    message = Message(
        message_id=10,
        date=datetime(2026, 11, 30, 12, 0, 0),
        chat=Chat(id=456, type="private"),
        reply_markup=keyboard,
    )
    middleware = AutoTrackOutgoingMiddleware()

    await middleware(AsyncMock(return_value=message), MagicMock(), MagicMock())

    assert 10 in _last_keyboard[456]
    _last_keyboard.pop(456, None)


@pytest.mark.asyncio
async def test_categories_after_expand_collapses_same_child(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    set_child_msg(456, 100, 999, "rich")
    callback = _callback(f"mreport:cats:{test_budget.id}")

    with (
        _patch_rich_send() as mock_send,
        _patch_rich_edit(result={"message_id": 999}) as mock_edit,
    ):
        await monthly_categories(callback, _state())

    mock_send.assert_not_awaited()
    mock_edit.assert_awaited_once()
    html = mock_edit.await_args.args[3]
    assert "Ещё" not in html
    assert "Итого" not in html
    assert html.count("  <tr>") == 6
    assert get_child_msg(456, 100) == (999, "rich")


@pytest.mark.asyncio
async def test_categories_all_falls_back_when_child_deleted(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    set_child_msg(456, 100, 999, "rich")
    callback = _callback(f"mreport:cats_all:{test_budget.id}", message_id=999)

    with (
        _patch_rich_send(message_id=1000) as mock_send,
        _patch_rich_edit(error="message to edit not found"),
    ):
        await monthly_categories_all(callback, _state())

    mock_send.assert_awaited_once()
    assert get_child_msg(456, 100) == (1000, "rich")


def test_monthly_report_callbacks_skip_auto_clean():
    from src.bot.middleware import _is_monthly_report_action

    assert _is_monthly_report_action("mreport:cats:1") is True
    assert _is_monthly_report_action("mreport:details:1") is True
    assert _is_monthly_report_action("mreport:cats_all:1") is True
    assert _is_monthly_report_action("mreport:hide") is True
    assert _is_monthly_report_action("monthly_prev") is True
    assert _is_monthly_report_action("monthly_next") is True
    assert _is_monthly_report_action("monthly_refresh") is True
    assert _is_monthly_report_action("menu_stats") is False
    assert _is_monthly_report_action("menu_monthly_report") is False
    assert _is_monthly_report_action(None) is False


@pytest.mark.asyncio
async def test_cleanup_middleware_keeps_monthly_keyboards_during_report():
    from datetime import datetime

    from aiogram.types import CallbackQuery, Chat, Message, User

    from src.bot.middleware import KeyboardCleanupMiddleware, _last_keyboard

    bot = MagicMock()
    bot.edit_message_reply_markup = AsyncMock()
    message = Message(
        message_id=100,
        date=datetime(2026, 12, 2, 12, 0, 0),
        chat=Chat(id=456, type="private"),
    )
    callback = CallbackQuery(
        id="cb1",
        from_user=User(id=99999, is_bot=False, first_name="Test"),
        chat_instance="chat",
        data="mreport:details:1",
        message=message,
    )
    _last_keyboard[456] = {100}
    middleware = KeyboardCleanupMiddleware()
    handler = AsyncMock()

    await middleware(handler, callback, {"bot": bot})

    handler.assert_awaited_once()
    bot.edit_message_reply_markup.assert_not_awaited()
    assert _last_keyboard[456] == {100}

    other = CallbackQuery(
        id="cb2",
        from_user=User(id=99999, is_bot=False, first_name="Test"),
        chat_instance="chat",
        data="menu_stats",
        message=message,
    )
    await middleware(handler, other, {"bot": bot})

    bot.edit_message_reply_markup.assert_awaited_once()
    assert 456 not in _last_keyboard


@pytest.mark.asyncio
async def test_category_tables_add_default_emoji(db_session, test_budget):
    await _add_category(db_session, test_budget, "Спорт", [500.0])

    rich, _, _ = await build_category_report(99999, test_budget)
    plain, _, _ = await build_category_report_plain(99999, test_budget)

    assert "🏋️ Спорт" in rich
    assert "🏋️ Спорт" in plain
