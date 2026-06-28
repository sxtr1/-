from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from bot.modes import MODE_LARGE, MODE_MAX_FLIP, MODE_MERGED

CB_BEST = "best"


def main_menu() -> ReplyKeyboardMarkup:
    from bot.modes import MODES

    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=MODES[mode_id].button)] for mode_id in (MODE_MAX_FLIP, MODE_MERGED, MODE_LARGE)],
        resize_keyboard=True,
        input_field_placeholder="Выберите режим flip…",
    )


def best_count_keyboard(search_mode: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Топ 3", callback_data=f"{CB_BEST}:{search_mode}:3"),
                InlineKeyboardButton(text="Топ 5", callback_data=f"{CB_BEST}:{search_mode}:5"),
                InlineKeyboardButton(text="Топ 10", callback_data=f"{CB_BEST}:{search_mode}:10"),
            ]
        ]
    )
