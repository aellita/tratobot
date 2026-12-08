import asyncio
import logging
import random
from datetime import timedelta

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.base import BaseStorage, StorageKey
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select

from ..bot.middleware import _last_keyboard
from ..core.config import settings
from ..db.database import async_session_maker
from ..db.models.models import User, UserSettings
from ..utils import phrases
from ..utils.helpers import get_msk_now, get_user_now
from .expense_service import get_today_expenses_grouped, get_today_expenses_sum

logger = logging.getLogger(__name__)


class EveningState(StatesGroup):
    filling = State()


EVENING_KB = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(
                text=phrases.BTN_SHOW_REPORT, callback_data="show_final_evening_report"
            )
        ],
    ]
)

INITIAL_TEXT = phrases.EVENING_INITIAL


def _build_container_text(session_expenses: list[str]) -> str:
    if not session_expenses:
        return INITIAL_TEXT
    expenses_text = "\n".join(session_expenses)
    return phrases.EVENING_CONTAINER.format(expenses=expenses_text)


def get_evening_message(
    limit: float,
    spent: float,
    available_cash: float,
    days_left: int,
    tomorrow: float | None = None,
) -> str:
    if spent == 0:
        if limit <= 0:
            return phrases.EVENING_ZERO_NO_MONEY
        return random.choice(
            [
                phrases.EVENING_ZERO_1.format(limit=int(limit)),
                phrases.EVENING_ZERO_2,
                phrases.EVENING_ZERO_3,
            ]
        )
    if spent <= limit:
        saved = limit - spent
        if spent < 0.5 * limit:
            return phrases.EVENING_GREEN_1.format(
                limit=int(limit), spent=int(spent), saved=int(saved)
            )
        options = [
            phrases.EVENING_GREEN_2.format(limit=int(limit), spent=int(spent)),
            phrases.EVENING_GREEN_4.format(spent=int(spent), saved=int(saved)),
        ]
        # «Лимит на завтра подрос» — только если он реально выше сегодняшнего.
        if tomorrow is not None and tomorrow > limit:
            options.append(phrases.EVENING_GREEN_3.format(limit=int(limit), spent=int(spent)))
        return random.choice(options)
    overdraft = spent - limit
    if spent > 3 * limit:
        return phrases.EVENING_OVER_SPECIAL.format(over=int(overdraft))
    if spent > 2 * limit:
        return phrases.EVENING_OVER_3.format(over=int(overdraft), days=min(5, days_left))
    days_to_grease = int(available_cash / overdraft) if overdraft > 0 else days_left
    days_to_grease = max(1, min(days_to_grease, days_left))
    return random.choice(
        [
            phrases.EVENING_OVER_1.format(over=int(overdraft), days=days_to_grease),
            phrases.EVENING_OVER_2.format(over=int(overdraft), days_left=days_left),
        ]
    )


_MONTH_NAMES_RU = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}


def _build_teaser(expense_lines: list[str], date_str: str) -> str:
    if not expense_lines:
        return INITIAL_TEXT
    quote_lines = [f"Сегодня, {date_str}:"]
    quote_lines.extend(expense_lines)
    blockquote = "<blockquote>" + "\n".join(quote_lines) + "</blockquote>"
    return f"{INITIAL_TEXT}\n\n{blockquote}"


def _teaser_state_action(current_state: str | None) -> str:
    """Skip only an already-open evening session; never clear a pending flow."""
    if current_state == EveningState.filling.state:
        return "skip"
    if current_state is not None:
        return "teaser"
    return "open"


async def send_evening_teaser(bot: Bot, storage: BaseStorage):
    logger.info("Запуск вечернего тизера в 22:00...")

    async with async_session_maker() as session:
        result = await session.execute(select(User.telegram_id))
        user_ids = result.scalars().all()

    for tg_id in user_ids:
        try:
            async with async_session_maker() as session:
                settings_result = await session.execute(
                    select(UserSettings).where(UserSettings.telegram_id == tg_id)
                )
                user_settings = settings_result.scalar_one_or_none()
                if user_settings and not user_settings.notifications_enabled:
                    continue

            from .budget_service import get_active_budget

            budget = await get_active_budget(tg_id)
            if not budget:
                continue

            storage_key = StorageKey(bot_id=bot.id, chat_id=tg_id, user_id=tg_id)
            state = FSMContext(storage=storage, key=storage_key)
            current_state = await state.get_state()
            action = _teaser_state_action(current_state)
            if action == "skip":
                logger.info(f"Пользователь {tg_id} уже в вечерней сессии, тизер пропущен")
                continue
            if action == "clear":
                logger.info(f"Сбрасываю зависшее состояние {current_state} перед вечерним тизером")
                await state.clear()

            today = get_msk_now()
            date_str = f"{today.day} {_MONTH_NAMES_RU[today.month]}"
            expense_lines = await get_today_expenses_grouped(tg_id)

            if expense_lines:
                teaser_text = _build_teaser(expense_lines, date_str)
            else:
                teaser_text = INITIAL_TEXT

            msg = await bot.send_message(tg_id, teaser_text, reply_markup=EVENING_KB)
            if action == "open":
                await state.set_state(EveningState.filling)
                await state.update_data(container_id=msg.message_id, session_expenses=[])
                logger.info(f"Вечерняя сессия открыта {tg_id}")
            else:
                logger.info(f"Тизер отправлен без вечерней сессии {tg_id}")
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Не удалось открыть вечернюю сессию для {tg_id}: {e}")

    logger.info("Рассылка вечерних сессий завершена.")


def _auto_close_state_action(current_state: str | None) -> str:
    if current_state is None:
        return "skip"
    if current_state == EveningState.filling.state:
        return "evening"
    return "preserve"


async def send_auto_close_reports(bot: Bot, storage: BaseStorage):
    logger.info("Запуск авто-закрытия дня в 23:30...")

    async with async_session_maker() as session:
        result = await session.execute(select(User.telegram_id))
        user_ids = result.scalars().all()

    for tg_id in user_ids:
        try:
            storage_key = StorageKey(bot_id=bot.id, chat_id=tg_id, user_id=tg_id)
            state = FSMContext(storage=storage, key=storage_key)
            current_state = await state.get_state()
            action = _auto_close_state_action(current_state)

            if action == "skip":
                continue

            is_evening_state = action == "evening"

            if is_evening_state:
                data = await state.get_data()
                container_id = data.get("container_id")
                if container_id:
                    try:
                        await bot.edit_message_reply_markup(
                            chat_id=tg_id, message_id=container_id, reply_markup=None
                        )
                    except Exception:
                        pass
            else:
                logger.info(
                    f"Авто-закрытие: состояние {current_state} сохранено, "
                    "отчёт отправлен без вечерней сессии"
                )

            total = await get_today_expenses_sum(tg_id)

            if is_evening_state:
                _last_keyboard.pop(tg_id, None)
                try:
                    await bot.delete_message(chat_id=tg_id, message_id=container_id)
                except Exception:
                    pass

            recovery_extra = ""
            if settings.RECOVERY_ENABLED:
                try:
                    from sqlalchemy import func
                    from sqlalchemy import select as sa_select

                    from ..db.database import async_session_maker as _asm
                    from ..db.models.models import Expense as _Expense
                    from ..services.budget_service import get_active_budget as _get_budget
                    from ..services.recovery_service import (
                        get_active_recovery,
                        is_small_overspend,
                        recalculate_days,
                        update_recovery_days,
                    )

                    budget = await _get_budget(tg_id)
                    if budget:
                        active = await get_active_recovery(tg_id)
                        if active:
                            # spent today
                            async with _asm() as session:
                                today_start = get_user_now().replace(
                                    hour=0, minute=0, second=0, microsecond=0
                                )
                                result = await session.execute(
                                    sa_select(func.sum(_Expense.amount)).where(
                                        _Expense.telegram_id == tg_id,
                                        _Expense.is_deleted == False,
                                        _Expense.date >= today_start,
                                    )
                                )
                                spent_today = result.scalar() or 0
                                from ..services.monthly_report import get_period_dates

                                period_start, period_end = get_period_dates(budget)
                                next_day = period_end + timedelta(days=1)  # noqa: E501
                                result = await session.execute(
                                    sa_select(func.sum(_Expense.amount)).where(
                                        _Expense.telegram_id == tg_id,
                                        _Expense.is_deleted == False,
                                        _Expense.date >= period_start,
                                        _Expense.date < next_day,
                                    )
                                )
                                spent_period = result.scalar() or 0
                            from ..services.budget_service import get_money_for_life

                            money_for_life = get_money_for_life(budget, spent_period)
                            days_left = budget.days_remaining
                            old_days = active.total_days
                            deficit = max(active.baseline * days_left - money_for_life, 0)
                            new_days = recalculate_days(deficit, active.baseline, active.target)
                            if new_days and new_days != old_days:
                                await update_recovery_days(tg_id, new_days)
                                cur_day = (
                                    get_user_now().date() - active.started_at.date()
                                ).days + 1
                                cur_day = max(cur_day, 1)
                                header = phrases.RECOVERY_EVENING_HEADER.format(
                                    cur=cur_day, total=old_days
                                )
                                day_word = "дней" if new_days % 10 != 1 else "день"
                                recovery_extra = (
                                    f"\n\n{header}\n"
                                    + phrases.RECOVERY_EVENING_SAVED.format(
                                        spent=int(spent_today),
                                        target=int(active.target),
                                        saved=int(max(active.target - spent_today, 0)),
                                    )
                                    + "\n"
                                    + phrases.RECOVERY_EVENING_SHORTENED.format(
                                        old=old_days, new=new_days, word=day_word
                                    )
                                )
                            else:
                                cur_day = (
                                    get_user_now().date() - active.started_at.date()
                                ).days + 1
                                cur_day = max(cur_day, 1)
                                total = new_days or old_days
                                header = phrases.RECOVERY_EVENING_HEADER.format(
                                    cur=cur_day, total=total
                                )
                                if spent_today <= active.target:
                                    if spent_today == active.target:
                                        recovery_extra = (
                                            f"\n\n{header}\n"
                                            + phrases.RECOVERY_EVENING_EXACT.format(
                                                spent=int(spent_today), target=int(active.target)
                                            )
                                            + f"\n{phrases.RECOVERY_EVENING_GOOD}"
                                        )
                                    else:
                                        saved = int(active.target - spent_today)
                                        recovery_extra = (
                                            f"\n\n{header}\n"
                                            + phrases.RECOVERY_EVENING_SAVED.format(
                                                spent=int(spent_today),
                                                target=int(active.target),
                                                saved=saved,
                                            )
                                        )
                                        # forecast only if positive
                                        if saved > 0:
                                            sim_deficit = max(
                                                active.baseline * days_left
                                                - (money_for_life + saved),
                                                0,
                                            )
                                            sim_days = recalculate_days(
                                                sim_deficit, active.baseline, active.target
                                            )
                                            if sim_days and sim_days < total:
                                                diff = total - sim_days
                                                recovery_extra += (
                                                    "\n"
                                                    + phrases.RECOVERY_EVENING_FORECAST.format(
                                                        n=diff,
                                                        word="дней" if diff % 10 != 1 else "день",
                                                    )
                                                )
                                else:
                                    if is_small_overspend(spent_today, active.target):
                                        recovery_extra = (
                                            f"\n\n{header}\n"
                                            + phrases.RECOVERY_EVENING_EXACT.format(
                                                spent=int(spent_today), target=int(active.target)
                                            )
                                            + f"\n{phrases.RECOVERY_EVENING_SLIGHT}"
                                        )
                                    else:
                                        recovery_extra = (
                                            f"\n\n{header}\n"
                                            + phrases.RECOVERY_EVENING_EXACT.format(
                                                spent=int(spent_today), target=int(active.target)
                                            )
                                            + f"\n{phrases.RECOVERY_EVENING_HEAVY}"
                                        )
                except Exception as e:
                    logger.error(f"Recovery evening failed {tg_id}: {e}", exc_info=True)

            kb = None
            if not settings.EXPENSE_SIMPLE_CHECK:
                kb = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text=phrases.BTN_BACK_MAIN, callback_data="report_back"
                            )
                        ],
                    ]
                )
            await bot.send_message(
                tg_id,
                random.choice(phrases.AUTO_CLOSE).format(total=f"{int(total):,}") + recovery_extra,
                reply_markup=kb,
            )

            if is_evening_state:
                await state.clear()
                logger.info(f"Авто-закрытие вечерней сессии {tg_id}")
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Ошибка авто-закрытия для {tg_id}: {e}")

    logger.info("Авто-закрытие дня завершено.")
