"""Tests for monthly card inline actions: categories, details, hide."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.bot.handlers.monthly_summary import (
    monthly_categories,
    monthly_categories_all,
    monthly_details,
    monthly_hide,
)
from src.bot.middleware import _is_monthly_action_keyboard
from src.db.models.models import Budget, Category, Expense
from src.services.monthly_report import (
    build_calculation_details_text,
    build_category_report,
    get_period_dates,
)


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


def _callback(data: str, telegram_id: int = 99999) -> MagicMock:
    callback = MagicMock()
    callback.data = data
    callback.from_user.id = telegram_id
    callback.message.chat.id = 456
    callback.answer = AsyncMock()
    callback.bot.send_message = AsyncMock()
    callback.message.edit_text = AsyncMock()
    callback.message.edit_reply_markup = AsyncMock()
    callback.message.delete = AsyncMock()
    return callback


def _state() -> MagicMock:
    state = MagicMock()
    state.clear = AsyncMock()
    return state


@pytest.mark.asyncio
async def test_category_report_shows_all_when_six_or_less(db_session, test_budget):
    for index in range(6):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])

    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 6
    assert collapsed is False
    assert text.count("•") == 6
    assert "Ещё" not in text
    assert "Итого:" in text


@pytest.mark.asyncio
async def test_category_report_uses_top_five_and_rest_line(db_session, test_budget):
    amounts = [8000.0, 7000.0, 6000.0, 5000.0, 4000.0, 3000.0, 2000.0, 1000.0]
    for index, amount in enumerate(amounts):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [amount])

    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 8
    assert collapsed is True
    assert text.count("•") == 5
    assert "Категория 6" not in text
    assert "Ещё 3 категории — 6 000 ₽ · 17%" in text


@pytest.mark.asyncio
async def test_category_report_expanded_shows_full_list(db_session, test_budget):
    for index in range(8):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])

    text, total_count, collapsed = await build_category_report(99999, test_budget, expanded=True)

    assert total_count == 8
    assert collapsed is False
    assert text.count("•") == 8
    assert "Ещё" not in text


@pytest.mark.asyncio
async def test_category_report_empty_period(db_session, test_budget):
    text, total_count, collapsed = await build_category_report(99999, test_budget)

    assert total_count == 0
    assert collapsed is False
    assert "трат нет" in text


@pytest.mark.asyncio
async def test_category_report_pluralizes_checks(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [100.0, 200.0])

    text, _, _ = await build_category_report(99999, test_budget)

    assert "2 чека" in text


@pytest.mark.asyncio
async def test_calculation_details_active_uses_canon(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])

    text = await build_calculation_details_text(99999, test_budget)

    assert "💵 Доход: 100 000 ₽" in text
    assert "📌 Обязательные: 30 000 ₽" in text
    assert "💸 Потрачено: 500 ₽" in text
    assert "💰 Остаток бюджета: 69 500 ₽" in text
    assert "📅 Дневной лимит:" in text
    assert "🗓 Прошло:" in text
    assert "⏳ Осталось:" in text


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

    assert "💰 Остаток бюджета: 3 000 ₽" in text
    assert "📅 Дневной лимит (базовый): 5 000 ₽/день" in text
    assert "🗓 Прошло: 31 день из 31" in text
    assert "⏳ Осталось: 0 дней" in text


@pytest.mark.asyncio
async def test_categories_handler_sends_message_with_expand_and_hide(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats:{test_budget.id}")

    await monthly_categories(callback, _state())

    callback.answer.assert_awaited_once()
    callback.bot.send_message.assert_awaited_once()
    kwargs = callback.bot.send_message.await_args.kwargs
    assert "Категории" in kwargs["text"]
    buttons = kwargs["reply_markup"].inline_keyboard[0]
    assert [button.text for button in buttons] == ["Все категории (7)", "Скрыть"]
    assert buttons[0].callback_data == f"mreport:cats_all:{test_budget.id}"


@pytest.mark.asyncio
async def test_categories_handler_six_uses_only_hide(db_session, test_budget):
    for index in range(6):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats:{test_budget.id}")

    await monthly_categories(callback, _state())

    kwargs = callback.bot.send_message.await_args.kwargs
    buttons = kwargs["reply_markup"].inline_keyboard[0]
    assert [button.text for button in buttons] == ["Скрыть"]


@pytest.mark.asyncio
async def test_categories_all_edits_message_and_leaves_hide(db_session, test_budget):
    for index in range(7):
        await _add_category(db_session, test_budget, f"Категория {index + 1}", [100.0])
    callback = _callback(f"mreport:cats_all:{test_budget.id}")

    await monthly_categories_all(callback, _state())

    callback.answer.assert_awaited_once()
    callback.message.edit_text.assert_awaited_once()
    args = callback.message.edit_text.await_args.args
    assert args[0].count("•") == 7
    buttons = callback.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard[0]
    assert [button.text for button in buttons] == ["Скрыть"]
    callback.bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_categories_all_ignores_not_modified(db_session, test_budget):
    callback = _callback(f"mreport:cats_all:{test_budget.id}")
    callback.message.edit_text = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message is not modified")
    )

    await monthly_categories_all(callback, _state())

    callback.answer.assert_awaited_once()
    callback.bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_categories_reject_foreign_budget(db_session, test_budget):
    callback = _callback(f"mreport:cats:{test_budget.id}", telegram_id=11111)

    await monthly_categories(callback, _state())

    callback.answer.assert_awaited_once()
    kwargs = callback.bot.send_message.await_args.kwargs
    assert "недоступен" in kwargs["text"]
    assert [button.text for button in kwargs["reply_markup"].inline_keyboard[0]] == ["Скрыть"]


@pytest.mark.asyncio
async def test_details_handler_sends_hide_keyboard(db_session, test_budget):
    await _add_category(db_session, test_budget, "Еда", [500.0])
    callback = _callback(f"mreport:details:{test_budget.id}")

    await monthly_details(callback, _state())

    callback.answer.assert_awaited_once()
    kwargs = callback.bot.send_message.await_args.kwargs
    assert "Детали расчёта" in kwargs["text"]
    assert [button.text for button in kwargs["reply_markup"].inline_keyboard[0]] == ["Скрыть"]


@pytest.mark.asyncio
async def test_category_report_escapes_user_category_names(db_session, test_budget):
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

    await monthly_details(callback, _state())

    kwargs = callback.bot.send_message.await_args.kwargs
    assert "недоступен" in kwargs["text"]


@pytest.mark.asyncio
async def test_hide_deletes_message_and_swallows_bad_request():
    callback = _callback("mreport:hide")
    callback.message.delete = AsyncMock(
        side_effect=TelegramBadRequest(method=MagicMock(), message="message to delete not found")
    )

    await monthly_hide(callback)

    callback.answer.assert_awaited_once()
    callback.message.delete.assert_awaited_once()
    callback.message.edit_reply_markup.assert_awaited_once_with(reply_markup=None)


@pytest.mark.asyncio
async def test_hide_deletes_message_on_success():
    callback = _callback("mreport:hide")

    await monthly_hide(callback)

    callback.answer.assert_awaited_once()
    callback.message.delete.assert_awaited_once()
    callback.message.edit_reply_markup.assert_not_awaited()


def test_monthly_card_keyboards_are_not_auto_cleaned():
    monthly = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="По категориям", callback_data="mreport:cats:1"),
                InlineKeyboardButton(text="Детали расчёта", callback_data="mreport:details:1"),
            ]
        ]
    )
    regular = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Меню", callback_data="menu_back")]]
    )

    assert _is_monthly_action_keyboard(monthly) is True
    assert _is_monthly_action_keyboard(regular) is False
    assert _is_monthly_action_keyboard(None) is False
