import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from ...db.models.models import Budget
from ...services.monthly_report import (
    build_calculation_details_text,
    build_category_report,
    build_category_report_plain,
    build_summary_data,
    format_summary_caption,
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
    get_monthly_card_actions_keyboard,
)
from ..rich_api import edit_rich_message_ex, send_rich_message
from ..widget_cache import (
    clear_child_msg,
    get_card_for_child,
    get_child_budget,
    get_child_msg,
    get_user_lock,
    set_child_msg,
)

logger = logging.getLogger(__name__)

router = Router()

_user_index: dict[int, int] = {}


def _set_index(telegram_id: int, idx: int):
    _user_index[telegram_id] = idx


def _get_index(telegram_id: int) -> int:
    return _user_index.get(telegram_id, 0)


def _nav_labels(budgets: list, budget_idx: int) -> tuple[bool, bool, str, str]:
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
    return has_prev, has_next, prev_label, next_label


async def _build_report_caption(
    telegram_id: int, budget_idx: int
) -> tuple[str, bool, bool, str, str]:
    budgets = await get_all_budgets(telegram_id)
    if not budgets or budget_idx < 0 or budget_idx >= len(budgets):
        return phrases.MONTHLY_EMPTY, False, False, "", ""

    budget = budgets[budget_idx]
    data = await build_summary_data(telegram_id, budget)
    caption = format_summary_caption(data)
    has_prev, has_next, prev_label, next_label = _nav_labels(budgets, budget_idx)
    return caption, has_prev, has_next, prev_label, next_label


async def _build_card_keyboard(telegram_id: int, budget_id: int):
    budgets = await get_all_budgets(telegram_id)
    idx = next((i for i, b in enumerate(budgets) if b.id == budget_id), None)
    if idx is None:
        return get_monthly_card_actions_keyboard(budget_id, show_refresh=True)
    has_prev, has_next, prev_label, next_label = _nav_labels(budgets, idx)
    return get_monthly_card_actions_keyboard(
        budget_id,
        has_prev=has_prev,
        has_next=has_next,
        prev_label=prev_label,
        next_label=next_label,
        show_refresh=True,
    )


async def _restore_card_keyboard(callback: CallbackQuery, budget_id: int, card_id: int) -> None:
    keyboard = await _build_card_keyboard(callback.from_user.id, budget_id)
    try:
        await callback.bot.edit_message_reply_markup(
            chat_id=callback.message.chat.id,
            message_id=card_id,
            reply_markup=keyboard,
        )
    except Exception:
        logger.info("Monthly card keyboard restore failed for %s", card_id)


async def _send_chart_for_index(
    bot: Bot,
    telegram_id: int,
    chat_id: int,
    budgets: list,
    idx: int,
    *,
    caption: str,
    reply_markup,
    force_new: bool = False,
    message_id: int | None = None,
) -> None:
    if idx < 0 or idx >= len(budgets):
        return
    budget = budgets[idx]
    await send_monthly_chart(
        bot,
        telegram_id,
        chat_id,
        budget,
        force_new=force_new,
        caption=caption,
        reply_markup=reply_markup,
        message_id=message_id,
    )


@router.callback_query(F.data == "menu_monthly_report")
async def cmd_monthly_report(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    try:
        budgets = await get_all_budgets(tg_id)
        if not budgets:
            await edit_rich_message_ex(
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
        caption, has_prev, has_next, prev_label, next_label = await _build_report_caption(
            tg_id, active_idx
        )
        budget = budgets[active_idx]
        keyboard = get_monthly_card_actions_keyboard(
            budget.id,
            has_prev=has_prev,
            has_next=has_next,
            prev_label=prev_label,
            next_label=next_label,
            show_refresh=True,
        )
        await _send_chart_for_index(
            bot,
            tg_id,
            chat_id,
            budgets,
            active_idx,
            caption=caption,
            reply_markup=keyboard,
            force_new=True,
        )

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
        caption, has_prev, has_next, prev_label, next_label = await _build_report_caption(
            tg_id, idx
        )
        budget = budgets[idx]
        keyboard = get_monthly_card_actions_keyboard(
            budget.id,
            has_prev=has_prev,
            has_next=has_next,
            prev_label=prev_label,
            next_label=next_label,
            show_refresh=True,
        )
        await _send_chart_for_index(
            bot,
            tg_id,
            chat_id,
            budgets,
            idx,
            caption=caption,
            reply_markup=keyboard,
            message_id=callback.message.message_id,
        )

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
        caption, has_prev, has_next, prev_label, next_label = await _build_report_caption(
            tg_id, new_idx
        )
        budget = budgets[new_idx]
        keyboard = get_monthly_card_actions_keyboard(
            budget.id,
            has_prev=has_prev,
            has_next=has_next,
            prev_label=prev_label,
            next_label=next_label,
            show_refresh=True,
        )
        await _send_chart_for_index(
            bot,
            tg_id,
            chat_id,
            budgets,
            new_idx,
            caption=caption,
            reply_markup=keyboard,
            message_id=callback.message.message_id,
        )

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
        caption, has_prev, has_next, prev_label, next_label = await _build_report_caption(
            tg_id, new_idx
        )
        budget = budgets[new_idx]
        keyboard = get_monthly_card_actions_keyboard(
            budget.id,
            has_prev=has_prev,
            has_next=has_next,
            prev_label=prev_label,
            next_label=next_label,
            show_refresh=True,
        )
        await _send_chart_for_index(
            bot,
            tg_id,
            chat_id,
            budgets,
            new_idx,
            caption=caption,
            reply_markup=keyboard,
            message_id=callback.message.message_id,
        )

    except Exception as e:
        logger.error("Monthly nav error: %s", e, exc_info=True)


def _parse_budget_id(data: str | None, prefix: str) -> int | None:
    if not data or not data.startswith(prefix):
        return None
    raw = data[len(prefix) :]
    return int(raw) if raw.isascii() and raw.isdigit() else None


async def _send_child(
    callback: CallbackQuery,
    rich_text: str,
    plain_text: str,
    keyboard,
) -> tuple[int, str]:
    chat_id = callback.message.chat.id
    result = await send_rich_message(callback.bot, chat_id, rich_text, keyboard)
    message_id = result.get("message_id") if result else None
    if message_id:
        return int(message_id), "rich"
    msg = await callback.bot.send_message(
        chat_id=chat_id,
        text=plain_text,
        reply_markup=keyboard,
    )
    return msg.message_id, "plain"


async def _edit_child(
    callback: CallbackQuery,
    child_id: int,
    kind: str,
    rich_text: str,
    plain_text: str,
    keyboard,
) -> bool:
    chat_id = callback.message.chat.id
    if kind == "rich":
        result, error = await edit_rich_message_ex(
            callback.bot, chat_id, child_id, rich_text, keyboard
        )
        if result is not None:
            return True
        if error and "message is not modified" in error:
            return True
        logger.warning("Monthly child rich edit failed: %s", error)
        return False
    try:
        await callback.bot.edit_message_text(
            chat_id=chat_id,
            message_id=child_id,
            text=plain_text,
            reply_markup=keyboard,
        )
        return True
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            return True
        logger.warning("Monthly child plain edit failed: %s", e)
        return False


async def _upsert_category_child(
    callback: CallbackQuery,
    budget: Budget,
    *,
    expanded: bool,
    card_id: int,
) -> None:
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    rich_text, total_count, collapsed = await build_category_report(
        tg_id, budget, expanded=expanded
    )
    keyboard = (
        get_category_expand_keyboard(budget.id, total_count) if collapsed else get_hide_keyboard()
    )
    plain_text: str | None = None

    async with get_user_lock(tg_id):
        child = get_child_msg(chat_id, card_id)
        if child is not None:
            child_id, kind = child
            if kind == "plain":
                plain_text, _, _ = await build_category_report_plain(
                    tg_id, budget, expanded=expanded
                )
            if await _edit_child(
                callback,
                child_id,
                kind,
                rich_text,
                plain_text or rich_text,
                keyboard,
            ):
                set_child_msg(chat_id, card_id, child_id, kind, budget.id)
                return
        if plain_text is None:
            plain_text, _, _ = await build_category_report_plain(tg_id, budget, expanded=expanded)
        child_id, kind = await _send_child(callback, rich_text, plain_text, keyboard)
        set_child_msg(chat_id, card_id, child_id, kind, budget.id)


@router.callback_query(F.data.startswith("mreport:cats:"))
async def monthly_categories(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    budget_id = _parse_budget_id(callback.data, "mreport:cats:")
    if budget_id is None:
        return
    card_id = callback.message.message_id
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        await _send_child(
            callback, phrases.MONTHLY_REPORT_GONE, phrases.MONTHLY_REPORT_GONE, get_hide_keyboard()
        )
        await _restore_card_keyboard(callback, budget_id, card_id)
        return
    try:
        await _upsert_category_child(callback, budget, expanded=False, card_id=card_id)
    finally:
        await _restore_card_keyboard(callback, budget.id, card_id)


@router.callback_query(F.data.startswith("mreport:cats_all:"))
async def monthly_categories_all(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    child_id = callback.message.message_id
    card_id = get_card_for_child(chat_id, child_id)
    budget_id = _parse_budget_id(callback.data, "mreport:cats_all:")
    if budget_id is None:
        return
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        await _send_child(
            callback, phrases.MONTHLY_REPORT_GONE, phrases.MONTHLY_REPORT_GONE, get_hide_keyboard()
        )
        if card_id is not None:
            await _restore_card_keyboard(callback, budget_id, card_id)
        return
    if card_id is not None:
        try:
            await _upsert_category_child(callback, budget, expanded=True, card_id=card_id)
        finally:
            await _restore_card_keyboard(callback, budget.id, card_id)
        return
    rich_text, _, _ = await build_category_report(tg_id, budget, expanded=True)
    plain_text, _, _ = await build_category_report_plain(tg_id, budget, expanded=True)
    keyboard = get_hide_keyboard()
    async with get_user_lock(tg_id):
        if not await _edit_child(callback, child_id, "rich", rich_text, plain_text, keyboard):
            await _send_child(callback, rich_text, plain_text, keyboard)


@router.callback_query(F.data.startswith("mreport:details:"))
async def monthly_details(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    tg_id = callback.from_user.id
    chat_id = callback.message.chat.id
    card_id = callback.message.message_id
    budget_id = _parse_budget_id(callback.data, "mreport:details:")
    if budget_id is None:
        return
    budget = await get_budget_by_id(tg_id, budget_id)
    if budget is None:
        await _send_child(
            callback, phrases.MONTHLY_REPORT_GONE, phrases.MONTHLY_REPORT_GONE, get_hide_keyboard()
        )
        await _restore_card_keyboard(callback, budget_id, card_id)
        return
    text = await build_calculation_details_text(tg_id, budget)
    keyboard = get_hide_keyboard()
    try:
        async with get_user_lock(tg_id):
            child = get_child_msg(chat_id, card_id)
            if child is not None:
                child_id, kind = child
                if await _edit_child(callback, child_id, kind, text, text, keyboard):
                    set_child_msg(chat_id, card_id, child_id, kind, budget_id)
                else:
                    child_id, kind = await _send_child(callback, text, text, keyboard)
                    set_child_msg(chat_id, card_id, child_id, kind, budget_id)
            else:
                child_id, kind = await _send_child(callback, text, text, keyboard)
                set_child_msg(chat_id, card_id, child_id, kind, budget_id)
    finally:
        await _restore_card_keyboard(callback, budget_id, card_id)


@router.callback_query(F.data == "mreport:hide")
async def monthly_hide(callback: CallbackQuery):
    await callback.answer()
    chat_id = callback.message.chat.id
    child_id = callback.message.message_id
    card_id = get_card_for_child(chat_id, child_id)
    budget_id = get_child_budget(chat_id, card_id) if card_id is not None else None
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
    if card_id is not None:
        clear_child_msg(chat_id, card_id)
        if budget_id is not None:
            await _restore_card_keyboard(callback, budget_id, card_id)
