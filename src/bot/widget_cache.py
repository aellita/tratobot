"""Widget and photo message cache for monthly chart.

In-memory cache with per-user locks to prevent race conditions.
Keys: (telegram_id, chat_id) -> message_id
"""

import asyncio
import logging
import time

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InputMediaPhoto

logger = logging.getLogger(__name__)

# Widget cache: (telegram_id, chat_id) -> message_id
_widget_cache: dict[tuple[int, int], int] = {}
# Photo cache: (telegram_id, chat_id) -> message_id
_photo_cache: dict[tuple[int, int], int] = {}
# Last photo send: (telegram_id, chat_id) -> (monotonic timestamp, message_id)
_last_photo: dict[tuple[int, int], tuple[float, int]] = {}
# Caption of the last force_new send, used to avoid cooldown collisions
_last_photo_caption: dict[tuple[int, int], str | None] = {}
# Child message cache: (chat_id, card_message_id) -> (child_message_id, kind)
_child_cache: dict[tuple[int, int], tuple[int, str]] = {}
# Child budget id: (chat_id, card_message_id) -> budget_id
_child_budget: dict[tuple[int, int], int] = {}
# Reverse child lookup: (chat_id, child_message_id) -> card_message_id
_child_to_card: dict[tuple[int, int], int] = {}
# Child cache timestamps for TTL pruning
_child_at: dict[tuple[int, int], float] = {}
# Per-user locks to prevent race conditions
_locks: dict[int, asyncio.Lock] = {}

FORCE_NEW_COOLDOWN = 2.0
CHILD_CACHE_TTL = 3600.0


def _get_lock(telegram_id: int) -> asyncio.Lock:
    """Get or create lock for user."""
    if telegram_id not in _locks:
        _locks[telegram_id] = asyncio.Lock()
    return _locks[telegram_id]


def get_user_lock(telegram_id: int) -> asyncio.Lock:
    """Public per-user lock shared by monthly report operations."""
    return _get_lock(telegram_id)


def _cache_key(telegram_id: int, chat_id: int) -> tuple[int, int]:
    return (telegram_id, chat_id)


# ─── Widget cache (legacy) ───


def set_widget_msg(telegram_id: int, chat_id: int, msg_id: int) -> None:
    """Store widget message_id for user in specific chat."""
    _widget_cache[_cache_key(telegram_id, chat_id)] = msg_id
    logger.debug("Widget cache set for %s in chat %s: msg_id=%s", telegram_id, chat_id, msg_id)


def get_widget_msg(telegram_id: int, chat_id: int) -> int | None:
    """Get cached widget message_id for user in specific chat."""
    return _widget_cache.get(_cache_key(telegram_id, chat_id))


def clear_widget_msg(telegram_id: int, chat_id: int) -> None:
    """Remove cached widget message_id for user in specific chat."""
    _widget_cache.pop(_cache_key(telegram_id, chat_id), None)
    logger.debug("Widget cache cleared for %s in chat %s", telegram_id, chat_id)


# ─── Photo cache (PNG card) ───


def set_photo_msg(telegram_id: int, chat_id: int, msg_id: int) -> None:
    """Store photo message_id for user in specific chat."""
    _photo_cache[(telegram_id, chat_id)] = msg_id
    logger.debug("Photo cache set for %s in chat %s: msg_id=%s", telegram_id, chat_id, msg_id)


def get_photo_msg(telegram_id: int, chat_id: int) -> int | None:
    """Get cached photo message_id for user in specific chat."""
    return _photo_cache.get((telegram_id, chat_id))


def clear_photo_msg(telegram_id: int, chat_id: int) -> None:
    """Remove cached photo message_id for user in specific chat."""
    _photo_cache.pop((telegram_id, chat_id), None)
    _last_photo.pop((telegram_id, chat_id), None)
    _last_photo_caption.pop((telegram_id, chat_id), None)
    logger.debug("Photo cache cleared for %s in chat %s", telegram_id, chat_id)


# ─── Child message cache (monthly card action results) ───


def set_child_msg(
    chat_id: int,
    card_message_id: int,
    child_message_id: int,
    kind: str = "rich",
    budget_id: int | None = None,
) -> None:
    _prune_child_cache()
    old = _child_cache.get((chat_id, card_message_id))
    if old is not None:
        _child_to_card.pop((chat_id, old[0]), None)
    _child_cache[(chat_id, card_message_id)] = (child_message_id, kind)
    _child_to_card[(chat_id, child_message_id)] = card_message_id
    _child_at[(chat_id, card_message_id)] = time.monotonic()
    if budget_id is not None:
        _child_budget[(chat_id, card_message_id)] = budget_id
    logger.debug(
        "Child cache set for chat %s card %s: child=%s kind=%s budget=%s",
        chat_id,
        card_message_id,
        child_message_id,
        kind,
        budget_id,
    )


def get_child_msg(chat_id: int, card_message_id: int) -> tuple[int, str] | None:
    key = (chat_id, card_message_id)
    created = _child_at.get(key)
    if created is not None and time.monotonic() - created > CHILD_CACHE_TTL:
        clear_child_msg(chat_id, card_message_id)
        return None
    return _child_cache.get(key)


def get_child_budget(chat_id: int, card_message_id: int) -> int | None:
    return _child_budget.get((chat_id, card_message_id))


def get_card_for_child(chat_id: int, child_message_id: int) -> int | None:
    return _child_to_card.get((chat_id, child_message_id))


def clear_child_msg(chat_id: int, card_message_id: int) -> None:
    old = _child_cache.pop((chat_id, card_message_id), None)
    _child_at.pop((chat_id, card_message_id), None)
    _child_budget.pop((chat_id, card_message_id), None)
    if old is not None:
        _child_to_card.pop((chat_id, old[0]), None)
    logger.debug("Child cache cleared for chat %s card %s", chat_id, card_message_id)


def _prune_child_cache() -> None:
    now = time.monotonic()
    for chat_id, card_id in list(_child_at):
        if now - _child_at[(chat_id, card_id)] > CHILD_CACHE_TTL:
            clear_child_msg(chat_id, card_id)


async def send_or_update_photo(
    bot: Bot,
    telegram_id: int,
    chat_id: int,
    png_bytes: bytes,
    force_new: bool = False,
    reply_markup: InlineKeyboardMarkup | None = None,
    caption: str | None = None,
    message_id: int | None = None,
) -> int | None:
    """Send new photo or update existing one with proper locking and fallback.

    Args:
        bot: Bot instance
        telegram_id: User ID
        chat_id: Chat ID
        png_bytes: PNG image bytes
        force_new: Ignore the cached message and send a fresh photo
        reply_markup: Optional inline keyboard attached to the photo
        caption: Optional HTML caption
        message_id: Exact message to edit (for report navigation)

    Returns:
        message_id of sent/updated photo, or None on failure
    """
    lock = _get_lock(telegram_id)
    async with lock:
        key = (telegram_id, chat_id)
        now = time.monotonic()
        if force_new:
            last = _last_photo.get(key)
            if (
                last is not None
                and now - last[0] < FORCE_NEW_COOLDOWN
                and _last_photo_caption.get(key) == caption
            ):
                last_id = last[1]
                if caption is not None:
                    try:
                        await bot.edit_message_caption(
                            chat_id=chat_id,
                            message_id=last_id,
                            caption=caption,
                            parse_mode=ParseMode.HTML,
                            reply_markup=reply_markup,
                        )
                    except TelegramBadRequest:
                        pass
                elif reply_markup is not None:
                    try:
                        await bot.edit_message_reply_markup(
                            chat_id=chat_id,
                            message_id=last_id,
                            reply_markup=reply_markup,
                        )
                    except TelegramBadRequest:
                        pass
                return last_id
            _photo_cache.pop(key, None)
        cached_msg_id = message_id or get_photo_msg(telegram_id, chat_id)
        if cached_msg_id:
            try:
                await bot.edit_message_media(
                    chat_id=chat_id,
                    message_id=cached_msg_id,
                    media=InputMediaPhoto(
                        media=BufferedInputFile(png_bytes, filename="report.png"),
                        caption=caption,
                        parse_mode=ParseMode.HTML if caption is not None else None,
                    ),
                    reply_markup=reply_markup,
                )
                _photo_cache[key] = cached_msg_id
                logger.debug("Photo updated for %s in chat %s", telegram_id, chat_id)
                return cached_msg_id
            except TelegramBadRequest as e:
                if "message is not modified" in str(e):
                    if caption is not None:
                        try:
                            await bot.edit_message_caption(
                                chat_id=chat_id,
                                message_id=cached_msg_id,
                                caption=caption,
                                parse_mode=ParseMode.HTML,
                                reply_markup=reply_markup,
                            )
                        except TelegramBadRequest:
                            pass
                    return cached_msg_id
                logger.warning("Photo edit failed, sending a new one: %s", e)
                _photo_cache.pop(key, None)
        # Send new photo
        msg = await bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(png_bytes, filename="report.png"),
            caption=caption,
            parse_mode=ParseMode.HTML if caption is not None else None,
            reply_markup=reply_markup,
            disable_notification=True,
        )
        _photo_cache[key] = msg.message_id
        _last_photo[key] = (now, msg.message_id)
        _last_photo_caption[key] = caption
        logger.debug(
            "Photo sent for %s in chat %s: msg_id=%s", telegram_id, chat_id, msg.message_id
        )
        return msg.message_id


def clear_all(telegram_id: int, chat_id: int) -> None:
    """Clear widget, photo and child message caches for user in chat."""
    _widget_cache.pop((telegram_id, chat_id), None)
    _photo_cache.pop((telegram_id, chat_id), None)
    _last_photo.pop((telegram_id, chat_id), None)
    _last_photo_caption.pop((telegram_id, chat_id), None)
    for key, (child_id, _) in list(_child_cache.items()):
        if key[0] == chat_id:
            _child_cache.pop(key, None)
            _child_at.pop(key, None)
            _child_budget.pop(key, None)
            _child_to_card.pop((chat_id, child_id), None)
    logger.debug("All cache cleared for %s in chat %s", telegram_id, chat_id)
