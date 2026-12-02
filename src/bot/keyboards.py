from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from src.core.config import settings
from src.utils import phrases
from src.utils.helpers import get_msk_now

from ..services.budget_service import get_active_budget
from .callbacks import RolloverCb


def get_main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=phrases.BTN_ADD_EXPENSE)],
            [
                KeyboardButton(text=phrases.BTN_DAILY_LIMIT),
                KeyboardButton(text=phrases.BTN_STATS),
            ],
            [
                KeyboardButton(text=phrases.BTN_SETTINGS),
                KeyboardButton(text=phrases.BTN_HELP),
            ],
        ],
        resize_keyboard=True,
        persistent=True,
    )


async def get_main_menu_keyboard(telegram_id: int = None):
    if settings.EXPENSE_SIMPLE_CHECK:
        return None
    status_label = phrases.BTN_DAILY_LIMIT
    if telegram_id:
        label = await _get_daily_limit_label(telegram_id)
        if label:
            status_label = label

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_ADD_EXPENSE, callback_data="menu_add")],
            [InlineKeyboardButton(text=status_label, callback_data="menu_status")],
            [InlineKeyboardButton(text=phrases.BTN_HISTORY, callback_data="menu_history")],
            [InlineKeyboardButton(text=phrases.BTN_SETTINGS, callback_data="menu_settings")],
            [InlineKeyboardButton(text=phrases.BTN_HELP, callback_data="menu_help")],
        ]
    )


async def _get_daily_limit_label(telegram_id: int) -> str | None:
    from ..services.expense_service import get_today_expenses_sum

    budget = await get_active_budget(telegram_id)
    if not budget:
        return None
    spent = await get_today_expenses_sum(telegram_id)
    remaining = max(int(budget.daily_limit) - int(spent), 0)
    text = f"{phrases.BTN_DAILY_LIMIT}: {remaining:,}₽"
    if len(text) > 64:
        return None
    return text


def get_settings_keyboard():
    buttons = [
        [InlineKeyboardButton(text=phrases.BTN_CHANGE_BUDGET, callback_data="change_budget")],
        [InlineKeyboardButton(text=phrases.BTN_PERIOD_START, callback_data="edit_period_start")],
        [InlineKeyboardButton(text=phrases.BTN_MANAGE_CATEGORIES, callback_data="menu_categories")],
        [
            InlineKeyboardButton(
                text=phrases.BTN_ADVANCED_PLANNING, callback_data="menu_advanced_planning"
            )
        ],
    ]
    if not settings.EXPENSE_SIMPLE_CHECK:
        buttons.append([InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="menu_back")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_advanced_planning_keyboard():
    buttons = [
        [InlineKeyboardButton(text=phrases.BTN_MANDATORY, callback_data="adv_mandatory")],
        [InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="menu_settings")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_change_budget_choice_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_CHANGE_BUDGET_ADD, callback_data="change_budget_add"
                )
            ],
            [
                InlineKeyboardButton(
                    text=phrases.BTN_CHANGE_BUDGET_RECALC, callback_data="change_budget_recalc"
                )
            ],
            [InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="menu_back")],
        ]
    )


def get_period_start_keyboard():
    today = get_msk_now()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_TODAY.format(day=today.day), callback_data="period_today"
                )
            ],
            [InlineKeyboardButton(text=phrases.BTN_FIRST_DAY, callback_data="period_first")],
            [InlineKeyboardButton(text=phrases.BTN_OTHER_DATE, callback_data="period_other")],
            [InlineKeyboardButton(text=phrases.BTN_CANCEL, callback_data="cancel")],
        ]
    )


def get_cancel_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_CANCEL, callback_data="cancel")],
        ]
    )


def get_onboarding_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_SKIP, callback_data="skip_step")],
            [InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="cancel")],
        ]
    )


def get_rounding_mode_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_ROUNDING_OFF, callback_data="rounding_off")],
            [InlineKeyboardButton(text=phrases.BTN_ROUNDING_10, callback_data="rounding_10")],
            [InlineKeyboardButton(text=phrases.BTN_ROUNDING_100, callback_data="rounding_100")],
            [InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="cancel")],
        ]
    )


def get_duplicate_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=phrases.BTN_DUP_DEL, callback_data="dup_del"),
                InlineKeyboardButton(text=phrases.BTN_DUP_CONFIRM, callback_data="dup_confirm"),
            ],
        ]
    )


def get_start_choice_keyboard():
    buttons = []
    if not settings.EXPENSE_SIMPLE_CHECK:
        buttons.append([InlineKeyboardButton(text=phrases.BTN_TO_MAIN, callback_data="open_menu")])
    buttons.append(
        [InlineKeyboardButton(text=phrases.BTN_RESTART_BUDGET, callback_data="reset_budget")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_stats_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text=phrases.BTN_VIEW_HISTORY, callback_data="menu_history"),
        ],
        [
            InlineKeyboardButton(
                text=phrases.BTN_MONTHLY_REPORT, callback_data="menu_monthly_report"
            ),
        ],
    ]
    if not settings.EXPENSE_SIMPLE_CHECK:
        buttons.append([InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="menu_back")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_rollover_keyboard(budget_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=phrases.BTN_ROLLOVER_KEEP,
        callback_data=RolloverCb(action="keep", budget_id=budget_id),
    )
    builder.button(
        text=phrases.BTN_ROLLOVER_EDIT,
        callback_data=RolloverCb(action="edit", budget_id=budget_id),
    )
    return builder.as_markup()


def get_keep_income_keyboard(amount: float) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_ROLLOVER_KEEP_INCOME.format(amount=int(amount)),
                    callback_data="rollover_keep_income",
                )
            ],
            [InlineKeyboardButton(text=phrases.BTN_CANCEL, callback_data="cancel")],
        ]
    )


def get_keep_date_keyboard(day: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_ROLLOVER_KEEP_DATE.format(day=day),
                    callback_data="rollover_keep_date",
                )
            ],
            [InlineKeyboardButton(text=phrases.BTN_CANCEL, callback_data="cancel")],
        ]
    )


def get_recovery_offer_keyboard(options: list) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    level_map = {
        "fast": phrases.BTN_RECOVERY_FAST,
        "balanced": phrases.BTN_RECOVERY_BALANCED,
        "soft": phrases.BTN_RECOVERY_SOFT,
    }
    for opt in options:
        label = level_map.get(opt.level, opt.level)
        rows.append(
            [InlineKeyboardButton(text=label, callback_data=f"recovery:choose:{opt.level}")]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=phrases.BTN_RECOVERY_DISMISS, callback_data="recovery:dismiss"
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_recovery_single_keyboard(level: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_RECOVERY_TRY, callback_data=f"recovery:choose:{level}"
                )
            ],
            [
                InlineKeyboardButton(
                    text=phrases.BTN_RECOVERY_DISMISS, callback_data="recovery:dismiss"
                )
            ],
        ]
    )


def get_recovery_active_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_RECOVERY_STOP, callback_data="recovery:stop")],
        ]
    )


def get_recovery_plan_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_RECOVERY_PLAN, callback_data="recovery:show_options"
                )
            ],
        ]
    )


def get_monthly_nav_keyboard(
    has_prev: bool, has_next: bool, prev_label: str = "", next_label: str = ""
) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    nav = []
    if has_prev:
        nav.append(
            InlineKeyboardButton(
                text=phrases.BTN_REPORT_PREV.format(month=prev_label),
                callback_data="monthly_prev",
            )
        )
    if has_next:
        nav.append(
            InlineKeyboardButton(
                text=phrases.BTN_REPORT_NEXT.format(month=next_label),
                callback_data="monthly_next",
            )
        )
    if nav:
        buttons.append(nav)
    buttons.append(
        [InlineKeyboardButton(text=phrases.BTN_REPORT_REFRESH, callback_data="monthly_refresh")]
    )
    if not settings.EXPENSE_SIMPLE_CHECK:
        buttons.append([InlineKeyboardButton(text=phrases.BTN_BACK, callback_data="menu_stats")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_monthly_card_actions_keyboard(
    budget_id: int,
    has_prev: bool = False,
    has_next: bool = False,
    prev_label: str = "",
    next_label: str = "",
    show_refresh: bool = False,
) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=phrases.BTN_MONTHLY_BY_CATEGORY,
                callback_data=f"mreport:cats:{budget_id}",
            ),
            InlineKeyboardButton(
                text=phrases.BTN_MONTHLY_DETAILS,
                callback_data=f"mreport:details:{budget_id}",
            ),
        ]
    ]
    nav: list[InlineKeyboardButton] = []
    if has_prev:
        nav.append(
            InlineKeyboardButton(
                text=phrases.BTN_REPORT_PREV.format(month=prev_label),
                callback_data="monthly_prev",
            )
        )
    if has_next:
        nav.append(
            InlineKeyboardButton(
                text=phrases.BTN_REPORT_NEXT.format(month=next_label),
                callback_data="monthly_next",
            )
        )
    if nav:
        buttons.append(nav)
    if show_refresh:
        buttons.append(
            [InlineKeyboardButton(text=phrases.BTN_REPORT_REFRESH, callback_data="monthly_refresh")]
        )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_hide_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=phrases.BTN_HIDE, callback_data="mreport:hide")]
        ]
    )


def get_category_expand_keyboard(budget_id: int, total_count: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=phrases.BTN_MONTHLY_SHOW_ALL.format(count=total_count),
                    callback_data=f"mreport:cats_all:{budget_id}",
                ),
                InlineKeyboardButton(
                    text=phrases.BTN_HIDE,
                    callback_data="mreport:hide",
                ),
            ]
        ]
    )
