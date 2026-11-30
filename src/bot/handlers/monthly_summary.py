import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from ...services.monthly_report import (
    build_calculation_details_text,
    build_category_report,
    build_summary_data,
    format_summary_text,
    get_all_budgets,
    get_budget_by_id,
    get_period_dates,
    is_period_active,
)
from ...utils import phrases
from ..chart_delivery import send_monthly_chart
from ..keyboards import (
    get_category_expand_keyboard,
    get_hide_keyboard,
    get_main_menu_keyboard,
    get_monthly_nav_keyboard,
)
from ..rich_api import edit_rich_message
from ..widget_cache import clear_all

logger = logging.getLogger(__name__)

router = Router()

_user_index: dict[int, int] = {}


def _set_index(telegram_id: int, idx: int):
    _user_index[telegram_id] = idx


def _get_index(telegram_id: int) -> int:
    return _user_index.get(telegram_id, 0)


async def _build_report_text(telegram_id: int, budget_idx: int) -> tuple[str, bool, bool, str, str]:
    budgets = await get_all_budgets(telegram_id)
    if not budgets or budget_idx < 0 or budget_idx >= len(budgets):
        return f"<p>{phrases.MONTHLY_EMPTY}</p>", False, False, "", ""

    has_prev = budget_idx < len(budgets) - 1
    has_next = budget_idx > 0
    prev_label = ""
    next_label = ""
    if has_prev:
        next_b = budgets[budget_idx + 1]
        ps, pe = get_period_dates(next_b)
        prev_label = f"{ps.strftime('%d.%m')}–{pe.strftime('%d.%m')}"
    if has_next:
        prev_b = budgets[budget_idx - 1]
        ps, pe = get_period_dates(prev_b)
        next_label = f"{ps.strftime('%d.%m')}–{pe.strftime('%d.%m')}"

    budget = budgets[budget_idx]
    data = await build_summary_data(telegram_id, budget)

    if data["total_spent"] == 0 and not data["active"]:
        return f"<p>{phrases.MONTHLY_EMPTY}</p>", has_prev, has_next, prev_label, next_label

    text = format_summary_text(data)
    return text, has_prev, has_next, prev_label, next_label


async def _send_chart_for_index(
    bot: Bot,
    telegram_id: int,
    chat_id: int,
    budgets: list,
    idx: int,
    force_new: bool = False,
) -> None:
    if idx < 0 or idx >= len(budgets):
        return
    budget = budgets[idx]
    await send_monthly_chart(bot, telegram_id, chat_id, budget, force_new=force_new)


@router.callback_query(F.data == "menu_monthly_report")
async def cmd_monthly_report(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    try:
        budgets = await get_all_budgets(tg_id)
        if not budgets:
            await edit_rich_message(
                bot,
                chat_id,
                callback.message.message_id,
                f"<p>{phrases.ERR_NO_BUDGET}</p>",
                await get_main_menu_keyboard(tg_id),
            )
            return

        active_idx = 0
        for i, b in enumerate(budgets):
            if is_period_active(b):
                active_idx = i
                break

        _set_index(tg_id, active_idx)
        text, has_prev, has_next, prev_label, next_label = await _build_report_text(
            tg_id, active_idx
        )
        kb = get_monthly_nav_keyboard(has_prev, has_next, prev_label, next_label)
        await edit_rich_message(
            bot,
            chat_id,
            callback.message.message_id,
            text,
            kb,
        )

        # Fresh content at the bottom of the chat.
        clear_all(tg_id, chat_id)
        await _send_chart_for_index(bot, tg_id, chat_id, budgets, active_idx, force_new=True)

    except Exception as e:
        logger.error("Monthly report error: %s", e, exc_info=True)


@router.callback_query(F.data == "monthly_refresh")
async def monthly_refresh(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    try:
        idx = _get_index(tg_id)
        budgets = await get_all_budgets(tg_id)
        if not budgets or idx >= len(budgets):
            return
        text, has_prev, has_next, prev_label, next_label = await _build_report_text(tg_id, idx)
        kb = get_monthly_nav_keyboard(has_prev, has_next, prev_label, next_label)
        await edit_rich_message(bot, chat_id, callback.message.message_id, text, kb)
        await _send_chart_for_index(bot, tg_id, chat_id, budgets, idx)

    except Exception as e:
        logger.error("Monthly refresh error: %s", e, exc_info=True)


@router.callback_query(F.data == "monthly_prev")
async def monthly_prev(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    try:
        idx = _get_index(tg_id)
        budgets = await get_all_budgets(tg_id)
        if idx >= len(budgets) - 1:
            return
        new_idx = idx + 1
        _set_index(tg_id, new_idx)
        text, has_prev, has_next, prev_label, next_label = await _build_report_text(tg_id, new_idx)
        kb = get_monthly_nav_keyboard(has_prev, has_next, prev_label, next_label)
        await edit_rich_message(bot, chat_id, callback.message.message_id, text, kb)
        await _send_chart_for_index(bot, tg_id, chat_id, budgets, new_idx)

    except Exception as e:
        logger.error("Monthly nav error: %s", e, exc_info=True)


@router.callback_query(F.data == "monthly_next")
async def monthly_next(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    try:
        idx = _get_index(tg_id)
        budgets = await get_all_budgets(tg_id)
        if idx <= 0:
            return
        new_idx = idx - 1
        _set_index(tg_id, new_idx)
        text, has_prev, has_next, prev_label, next_label = await _build_report_text(tg_id, new_idx)
        kb = get_monthly_nav_keyboard(has_prev, has_next, prev_label, next_label)
        await edit_rich_message(bot, chat_id, callback.message.message_id, text, kb)
        await _send_chart_for_index(bot, tg_id, chat_id, budgets, new_idx)

    except Exception as e:
        logger.error("Monthly nav error: %s", e, exc_info=True)


def _parse_budget_id(data: str | None, prefix: str) -> int | None:
    if not data or not data.startswith(prefix):
        return None
    raw = data[len(prefix) :]
    return int(raw) if raw.isascii() and raw.isdigit() else None


async def _send_expanded_message(callback: CallbackQuery, text: str, reply_markup) -> None:
    await callback.bot.send_message(
        chat_id=callback.message.chat.id,
        text=text,
        reply_markup=reply_markup,
    )


@router.callback_query(F.data.startswith("mreport:cats:"))
async def monthly_categories(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    budget_id = _parse_budget_id(callback.data, "mreport:cats:")
    if budget_id is None:
        return
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        await _send_expanded_message(callback, phrases.MONTHLY_REPORT_GONE, get_hide_keyboard())
        return
    text, total_count, collapsed = await build_category_report(tg_id, budget)
    keyboard = (
        get_category_expand_keyboard(budget.id, total_count) if collapsed else get_hide_keyboard()
    )
    await _send_expanded_message(callback, text, keyboard)


@router.callback_query(F.data.startswith("mreport:cats_all:"))
async def monthly_categories_all(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    budget_id = _parse_budget_id(callback.data, "mreport:cats_all:")
    if budget_id is None:
        return
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        text = phrases.MONTHLY_REPORT_GONE
        keyboard = get_hide_keyboard()
    else:
        text, _, _ = await build_category_report(tg_id, budget, expanded=True)
        keyboard = get_hide_keyboard()
    try:
        await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            return
        logger.warning("Monthly categories expand failed: %s", e)
        await _send_expanded_message(callback, text, keyboard)
    except AttributeError:
        await _send_expanded_message(callback, text, keyboard)


@router.callback_query(F.data.startswith("mreport:details:"))
async def monthly_details(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    budget_id = _parse_budget_id(callback.data, "mreport:details:")
    if budget_id is None:
        return
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        await _send_expanded_message(callback, phrases.MONTHLY_REPORT_GONE, get_hide_keyboard())
        return
    text = await build_calculation_details_text(tg_id, budget)
    await _send_expanded_message(callback, text, get_hide_keyboard())


@router.callback_query(F.data == "mreport:hide")
async def monthly_hide(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.delete()
    except TelegramBadRequest:
        logger.info("Monthly details message already gone or too old")
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.info("Monthly details keyboard cleanup failed")
    except AttributeError:
        logger.info("Monthly details message is inaccessible")
