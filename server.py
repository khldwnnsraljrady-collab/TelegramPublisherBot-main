import os
import asyncio
import html
import time
from typing import List, Optional
from datetime import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    BufferedInputFile,
    InputMediaPhoto,
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
)
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest
from dotenv import load_dotenv

from locales import LANGUAGES, DEFAULT_LANG, TEXTS, t
from database import (
    init_db,
    get_or_create_user,
    get_user,
    increment_referrals,
    get_stats,
    get_total_users,
    set_user_language,
    create_post,
    get_active_posts,
    get_all_posts,
    get_post,
    update_post,
    delete_post,
    toggle_post,
)


# =========================================================
# تحميل المتغيرات
# =========================================================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")

ADMIN_TELEGRAM_ID = int(
    os.getenv("ADMIN_TELEGRAM_ID", "6002805119")
)

# =========================================================
# القنوات المطلوب الاشتراك بها (متعددة)
# =========================================================
CHANNELS = [
    {"username": "@KhaldounSoft", "link": "https://t.me/KhaldounSoft"},
    {"username": "@OblivionX8",  "link": "https://t.me/OblivionX8"},
]

BASE_URL = os.getenv(
    "BASE_URL",
    "https://aivideo.apps.bot-hosting.cloud",
).rstrip("/")

MAX_PHOTOS = 10
MAX_PHOTO_SIZE = 10 * 1024 * 1024
SESSION_TIMEOUT = int(os.getenv("SESSION_TIMEOUT", "60"))


if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not configured")


# =========================================================
# إنشاء البوت
# =========================================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# =========================================================
# FSM لحالات إدارة المنشورات
# =========================================================

class PostForm(StatesGroup):
    waiting_button_text = State()
    waiting_content = State()
    waiting_url = State()
    waiting_url_button_text = State()
    waiting_duration = State()
    waiting_start_date = State()
    waiting_end_date = State()
    editing_field = State()
    editing_value = State()


# =========================================================
# تخزين الجلسات
# =========================================================

_sessions: dict[str, dict] = {}


# =========================================================
# lifespan
# =========================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    polling_task = asyncio.create_task(dp.start_polling(bot))

    try:
        yield
    finally:
        for sid, sess in list(_sessions.items()):
            timer = sess.get("timer")
            if timer:
                timer.cancel()
        _sessions.clear()

        try:
            await dp.stop_polling()
        except Exception:
            pass

        polling_task.cancel()
        try:
            await polling_task
        except asyncio.CancelledError:
            pass

        await bot.session.close()


app = FastAPI(
    title="Telegram Referral Camera",
    lifespan=lifespan,
)

templates = Jinja2Templates(directory="templates")


# =========================================================
# التحقق من الاشتراك (متعدد القنوات)
# =========================================================

async def check_subscription(user_id: int) -> bool:
    """يتحقق أن المستخدم مشترك في جميع القنوات المطلوبة."""
    for channel in CHANNELS:
        try:
            member = await bot.get_chat_member(
                chat_id=channel["username"],
                user_id=user_id,
            )
            status = member.status
            print(
                f"[SUBSCRIPTION] user={user_id} "
                f"channel={channel['username']} status={status}"
            )

            if status not in {"creator", "administrator", "member"}:
                return False

        except TelegramBadRequest as error:
            msg = str(error).lower()
            print(
                f"[SUBSCRIPTION ERROR] user={user_id} "
                f"channel={channel['username']}: {error}"
            )
            if "user not found" in msg or "participant" in msg:
                return False
            # أي خطأ آخر (صلاحيات، قناة غير موجودة...) => نعتبره غير مشترك
            return False

        except Exception as error:
            print(
                f"[SUBSCRIPTION ERROR] user={user_id} "
                f"channel={channel['username']}: {error}"
            )
            return False

    return True


# =========================================================
# لوحة اختيار اللغة
# =========================================================

def get_language_keyboard():
    buttons = []
    row = []
    for code, info in LANGUAGES.items():
        row.append(
            InlineKeyboardButton(
                text=f"{info['flag']} {info['name']}",
                callback_data=f"lang:{code}",
            )
        )
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# =========================================================
# لوحة الاشتراك (زر لكل قناة + زر تأكيد)
# =========================================================

def get_subscription_keyboard(lang: str):
    rows = []
    for ch in CHANNELS:
        rows.append([
            InlineKeyboardButton(
                text=f"📢 {t(lang, 'btn_subscribe')} — {ch['username']}",
                url=ch["link"],
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text=t(lang, "btn_confirm_sub"),
            callback_data="check_sub",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def channels_list_text() -> str:
    return "\n".join(f"• {ch['link']}" for ch in CHANNELS)


# =========================================================
# لوحة الأدمن / المستخدم
# =========================================================

def get_admin_keyboard(lang: str):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "btn_stats"))],
            [KeyboardButton(text=t(lang, "btn_manage_posts"))],
            [KeyboardButton(text=t(lang, "change_language"))],
            [KeyboardButton(text=t(lang, "btn_start"))],
        ],
        resize_keyboard=True,
        persistent=True,
    )


def get_user_keyboard(lang: str, post_button_text: str = ""):
    rows = []
    if post_button_text:
        rows.append([KeyboardButton(text=post_button_text)])
    rows.append([KeyboardButton(text=t(lang, "change_language"))])
    rows.append([KeyboardButton(text=t(lang, "btn_start"))])

    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        persistent=True,
    )


# =========================================================
# إرسال الواجهة الرئيسية
# =========================================================

async def send_main_dashboard(message_or_call, user, lang: str = DEFAULT_LANG):

    user_id = user.id
    name = user.full_name
    username = user.username or ""

    db_user, is_new = await get_or_create_user(
        telegram_id=user_id,
        name=name,
        username=username,
    )

    if is_new:
        username_text = (
            f"@{username}" if username
            else t("ar", "no_username")
        )
        total = await get_total_users()

        admin_notice = (
            f"👤 <b>{t('ar', 'new_user_notice')}</b>\n\n"
            f"{t('ar', 'new_user_name')}: {html.escape(name)}\n"
            f"{t('ar', 'new_user_username')}: {html.escape(username_text)}\n"
            f"{t('ar', 'new_user_id')}: <code>{user_id}</code>\n"
            f"🌍 Language: {lang}\n"
            f"{t('ar', 'new_user_total')}: {total}"
        )

        try:
            await bot.send_message(
                chat_id=ADMIN_TELEGRAM_ID,
                text=admin_notice,
                parse_mode="HTML",
            )
        except Exception as error:
            print(f"فشل إرسال إشعار المستخدم الجديد: {error}")

    username_text = f"@{username}" if username else t(lang, "no_username")

    welcome_text = (
        f"{t(lang, 'welcome', name=html.escape(name))}\n\n"
        f"{t(lang, 'your_id')}: <code>{user_id}</code>\n"
        f"{t(lang, 'your_username')}: {html.escape(username_text)}\n\n"
        f"{t(lang, 'your_link')}\n"
        f"{BASE_URL}/?q={user_id}\n\n"
        f"<b>{t(lang, 'steps_title')}</b>\n"
        f"{t(lang, 'step1')}\n"
        f"{t(lang, 'step2')}\n"
        f"{t(lang, 'step3')}\n\n"
        f"{t(lang, 'your_referrals')}: <b>{db_user.referrals}</b>"
    )

    post_btn = ""
    if user_id != ADMIN_TELEGRAM_ID:
        active_posts = await get_active_posts()
        if active_posts:
            post_btn = active_posts[0].button_text

    if user_id == ADMIN_TELEGRAM_ID:
        keyboard = get_admin_keyboard(lang)
    else:
        keyboard = get_user_keyboard(lang, post_btn)

    if isinstance(message_or_call, Message):
        await message_or_call.answer(
            welcome_text,
            reply_markup=keyboard,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    else:
        await message_or_call.message.answer(
            welcome_text,
            reply_markup=keyboard,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )


# =========================================================
# /start
# =========================================================

@dp.message(CommandStart())
async def start_handler(message: Message):

    user_id = message.from_user.id

    existing = await get_user(user_id)

    if not existing or not existing.language:
        await message.answer(
            t(DEFAULT_LANG, "choose_language"),
            reply_markup=get_language_keyboard(),
        )
        return

    lang = existing.language

    is_subscribed = await check_subscription(user_id)

    if not is_subscribed:
        sub_text = (
            f"{t(lang, 'must_subscribe')}\n\n"
            f"{channels_list_text()}\n\n"
            f"{t(lang, 'subscribe_hint')}"
        )
        await message.answer(
            sub_text,
            reply_markup=get_subscription_keyboard(lang),
            parse_mode="HTML",
        )
        return

    await send_main_dashboard(message, message.from_user, lang)


# =========================================================
# معالج اختيار اللغة
# =========================================================

@dp.callback_query(F.data.startswith("lang:"))
async def language_callback(call: CallbackQuery):

    code = call.data.split(":")[1]
    if code not in LANGUAGES:
        await call.answer("Invalid language", show_alert=True)
        return

    user_id = call.from_user.id

    existing = await get_user(user_id)
    if existing:
        await set_user_language(user_id, code)
    else:
        await get_or_create_user(
            telegram_id=user_id,
            name=call.from_user.full_name,
            username=call.from_user.username or "",
        )
        await set_user_language(user_id, code)

    await call.answer(t(code, "lang_changed"))

    try:
        await call.message.delete()
    except Exception:
        pass

    is_subscribed = await check_subscription(user_id)

    if not is_subscribed:
        sub_text = (
            f"{t(code, 'must_subscribe')}\n\n"
            f"{channels_list_text()}\n\n"
            f"{t(code, 'subscribe_hint')}"
        )
        await call.message.answer(
            sub_text,
            reply_markup=get_subscription_keyboard(code),
            parse_mode="HTML",
        )
        return

    await send_main_dashboard(call, call.from_user, code)


# =========================================================
# زر تأكيد الاشتراك
# =========================================================

@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(call: CallbackQuery):

    user_id = call.from_user.id
    user = await get_user(user_id)
    lang = user.language if user else DEFAULT_LANG

    is_subscribed = await check_subscription(user_id)

    if is_subscribed:
        await call.answer(t(lang, "sub_success"))
        try:
            await call.message.delete()
        except Exception:
            pass
        await send_main_dashboard(call, call.from_user, lang)
        return

    await call.answer(t(lang, "sub_failed"), show_alert=True)


# =========================================================
# زر تغيير اللغة
# =========================================================

@dp.message(F.text.in_({
    t(code, "change_language") for code in LANGUAGES
}))
async def change_language_handler(message: Message):

    user = await get_user(message.from_user.id)
    lang = user.language if user else DEFAULT_LANG

    await message.answer(
        t(lang, "choose_language"),
        reply_markup=get_language_keyboard(),
    )


# =========================================================
# إحصائيات البوت
# =========================================================

@dp.message(F.text.in_({
    t(code, "btn_stats") for code in LANGUAGES
}))
async def stats_handler(message: Message):

    if message.from_user.id != ADMIN_TELEGRAM_ID:
        return

    user = await get_user(message.from_user.id)
    lang = user.language if user else DEFAULT_LANG

    stats = await get_stats()

    text = (
        f"{t(lang, 'stats_title')}\n\n"
        f"{t(lang, 'stats_total')}: <b>{stats['total']}</b>\n"
        f"{t(lang, 'stats_today')}: <b>{stats['today']}</b>\n"
        f"{t(lang, 'stats_7days')}: <b>{stats['last_7_days']}</b>\n"
        f"{t(lang, 'stats_month')}: <b>{stats['this_month']}</b>"
    )

    await message.answer(text, parse_mode="HTML")


# =========================================================
# إدارة المنشورات — القائمة الرئيسية
# =========================================================

@dp.message(F.text.in_({
    t(code, "btn_manage_posts") for code in LANGUAGES
}))
async def manage_posts_handler(message: Message):

    if message.from_user.id != ADMIN_TELEGRAM_ID:
        return

    user = await get_user(message.from_user.id)
    lang = user.language if user else DEFAULT_LANG

    posts = await get_all_posts()

    if not posts:
        text = (
            f"{t(lang, 'posts_title')}\n\n"
            f"{t(lang, 'posts_none')}"
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=t(lang, "posts_add"),
                        callback_data="post:add",
                    )
                ],
            ]
        )
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    text = f"{t(lang, 'posts_title')}\n\n"
    buttons = []

    for p in posts[:10]:
        status = (
            t(lang, "posts_active_now") if p.is_active
            else t(lang, "posts_inactive")
        )
        text += (
            f"🔹 <b>{html.escape(p.button_text)}</b>\n"
            f"   {status}\n"
            f"   {html.escape(p.content[:50])}...\n\n"
        )

        buttons.append([
            InlineKeyboardButton(
                text=f"✏️ {p.button_text[:20]}",
                callback_data=f"post:edit:{p.id}",
            ),
            InlineKeyboardButton(
                text="🗑",
                callback_data=f"post:delete:{p.id}",
            ),
            InlineKeyboardButton(
                text=(
                    t(lang, "posts_toggle_off") if p.is_active
                    else t(lang, "posts_toggle_on")
                ),
                callback_data=f"post:toggle:{p.id}",
            ),
        ])

    buttons.append([
        InlineKeyboardButton(
            text=t(lang, "posts_add"),
            callback_data="post:add",
        )
    ])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# =========================================================
# إدارة المنشورات — إضافة جديدة (FSM)
# =========================================================

@dp.callback_query(F.data == "post:add")
async def post_add_start(call: CallbackQuery, state: FSMContext):

    if call.from_user.id != ADMIN_TELEGRAM_ID:
        await call.answer("❌", show_alert=True)
        return

    user = await get_user(call.from_user.id)
    lang = user.language if user else DEFAULT_LANG

    await state.update_data(lang=lang)
    await state.set_state(PostForm.waiting_button_text)

    await call.message.answer(
        t(lang, "posts_add_step1"),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=t(lang, "posts_cancel_btn"),
                        callback_data="post:cancel",
                    )
                ],
            ]
        ),
    )
    await call.answer()


# =========================================================
# إدارة المنشورات — إلغاء
# =========================================================

@dp.callback_query(F.data == "post:cancel")
async def post_cancel(call: CallbackQuery, state: FSMContext):

    data = await state.get_data()
    lang = data.get("lang", DEFAULT_LANG)

    await state.clear()

    try:
        await call.message.delete()
    except Exception:
        pass

    await call.message.answer(t(lang, "posts_cancelled"))
    await call.answer()


# =========================================================
# إدارة المنشورات — استقبال اسم الزر
# =========================================================

@dp.message(PostForm.waiting_button_text)
async def post_add_button_text(message: Message, state: FSMContext):

    data = await state.get_data()
    lang = data.get("lang", DEFAULT_LANG)

    text = (message.text or "").strip()
    if not text or len(text) > 60:
        await message.answer(t(lang, "posts_error"))
        return

    await state.update_data(button_text=text)
    await state.set_state(PostForm.waiting_content)

    await message.answer(t(lang, "posts_add_step2"))


# =========================================================
# إدارة المنشورات — استقبال نص المنشور
# =========================================================

@dp.message(PostForm.waiting_content)
async def post_add_content(message: Message, state: FSMContext):

    data = await state.get_data()
    lang = data.get("lang", DEFAULT_LANG)

    text = (message.text or "").strip()
    if not text:
        await message.answer(t(lang, "posts_error"))
        return

    await state.update_data(content=text)
    await state.set_state(PostForm.waiting_url)

    await message.answer(t(lang, "posts_add_step3"))


# =========================================================
# إدارة المنشورات — استقبال الرابط
# =========================================================

@dp.message(PostForm.waiting_url)
async def post_add_url(message: Message, state: FSMContext):

    data = await state.get_data()
    lang = data.get("lang", DEFAULT_LANG)

    text = (message.text or "").strip()

    if text == "/skip":
        await state.update_data(url="", url_button_text="")
        await state.set_state(PostForm.waiting_duration)
        await message.answer(
            t(lang, "posts_add_step5"),
            reply_markup=InlineKeyb
            )
