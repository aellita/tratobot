"""Tests for monthly_summary handlers (delivery + navigation)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.bot.handlers.monthly_summary import (
    _build_report_caption,
    cmd_monthly_report,
    monthly_refresh,
)
from src.db.models.models import Budget


def _budget(month: str, budget_id: int = 1) -> Budget:
    return Budget(
        id=budget_id,
        telegram_id=99999,
        month=month,
        total_income=100000.0,
        mandatory_payments=20000.0,
        black_day_fund=10000.0,
        period_start_day=1,
    )


@pytest.mark.asyncio
async def test_empty_period_keeps_navigation_buttons():
    budgets = [_budget("2026-11", 1), _budget("2026-10", 2)]

    with (
        patch(
            "src.bot.handlers.monthly_summary.get_all_budgets",
            new_callable=AsyncMock,
            return_value=budgets,
        ),
        patch(
            "src.bot.handlers.monthly_summary.build_summary_data",
            new_callable=AsyncMock,
            return_value={"total_spent": 0.0, "active": False},
        ),
        patch(
            "src.bot.handlers.monthly_summary.format_summary_caption",
            return_value="caption",
        ),
    ):
        caption, has_prev, has_next, prev_label, next_label = await _build_report_caption(99999, 0)

    assert caption == "caption"
    assert has_prev is True
    assert has_next is False
    assert prev_label
    assert next_label == ""


@pytest.mark.asyncio
async def test_cmd_monthly_report_sends_chart_once():
    budget = _budget("2026-11")
    callback = MagicMock()
    callback.from_user.id = 99999
    callback.message.chat.id = 456
    callback.message.message_id = 100
    callback.answer = AsyncMock()
    state = MagicMock()
    state.clear = AsyncMock()
    bot = MagicMock()

    with (
        patch(
            "src.bot.handlers.monthly_summary.get_all_budgets",
            new_callable=AsyncMock,
            return_value=[budget],
        ),
        patch("src.bot.handlers.monthly_summary.is_period_active", return_value=True),
        patch(
            "src.bot.handlers.monthly_summary.build_summary_data",
            new_callable=AsyncMock,
            return_value={"total_spent": 100.0, "active": True},
        ),
        patch(
            "src.bot.handlers.monthly_summary.format_summary_caption",
            return_value="caption",
        ),
        patch(
            "src.bot.handlers.monthly_summary.send_monthly_chart",
            new_callable=AsyncMock,
        ) as mock_chart,
        patch(
            "src.bot.handlers.monthly_summary.edit_rich_message_ex",
            new_callable=AsyncMock,
        ) as mock_edit_rich,
    ):
        await cmd_monthly_report(callback, state, bot)

    mock_chart.assert_awaited_once()
    mock_edit_rich.assert_not_awaited()
    kwargs = mock_chart.await_args.kwargs
    assert kwargs["force_new"] is True
    assert kwargs["caption"] == "caption"
    keyboard = kwargs["reply_markup"]
    assert keyboard.inline_keyboard[0][0].callback_data == f"mreport:cats:{budget.id}"
    assert keyboard.inline_keyboard[0][1].callback_data == f"mreport:details:{budget.id}"
    assert keyboard.inline_keyboard[-1][0].callback_data == "monthly_refresh"
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_monthly_refresh_updates_same_photo_with_caption():
    budgets = [_budget("2026-11", 1), _budget("2026-10", 2)]
    callback = MagicMock()
    callback.from_user.id = 99999
    callback.message.chat.id = 456
    callback.message.message_id = 100
    callback.answer = AsyncMock()
    state = MagicMock()
    state.clear = AsyncMock()
    bot = MagicMock()

    with (
        patch(
            "src.bot.handlers.monthly_summary.get_all_budgets",
            new_callable=AsyncMock,
            return_value=budgets,
        ),
        patch(
            "src.bot.handlers.monthly_summary.build_summary_data",
            new_callable=AsyncMock,
            return_value={"total_spent": 100.0, "active": True},
        ),
        patch(
            "src.bot.handlers.monthly_summary.format_summary_caption",
            return_value="caption",
        ),
        patch(
            "src.bot.handlers.monthly_summary.send_monthly_chart",
            new_callable=AsyncMock,
        ) as mock_chart,
    ):
        await monthly_refresh(callback, state, bot)

    mock_chart.assert_awaited_once()
    kwargs = mock_chart.await_args.kwargs
    assert kwargs["caption"] == "caption"
    assert kwargs["message_id"] == 100
    assert kwargs["force_new"] is False
    assert kwargs["reply_markup"].inline_keyboard[-1][0].callback_data == "monthly_refresh"


def test_nav_buttons_keep_period_date_labels():
    from src.bot.keyboards import get_monthly_card_actions_keyboard

    keyboard = get_monthly_card_actions_keyboard(
        1,
        has_prev=True,
        has_next=True,
        prev_label="01.11–30.11",
        next_label="01.09–30.09",
        show_refresh=True,
    )

    assert keyboard.inline_keyboard[1][0].text == "◀️ 01.11–30.11"
    assert keyboard.inline_keyboard[1][1].text == "01.09–30.09 ▶️"
    assert keyboard.inline_keyboard[2][0].text == "🔄 Обновить"
