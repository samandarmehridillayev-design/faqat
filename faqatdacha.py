import asyncio
import html
import json
import logging
import os
import sqlite3
import uuid
from typing import Optional

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import BaseFilter, Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    Message,
    ReplyKeyboardMarkup,
    TelegramObject,
    WebAppInfo,
)

# ==================== SOZLAMALAR ====================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9049914938:AAEVUpbuWTLZ91S3iMvTFBF1ZQFyV5rH6hY").strip()

CHANNEL_ID: int | str = os.getenv("CHANNEL_ID", "@faqatdacha").strip()
CHANNEL_URL: str = os.getenv("CHANNEL_URL", "https://t.me/faqatdacha").strip()
MINI_APP_URL: str = os.getenv("MINI_APP_URL", "https://mini-gflj.onrender.com").strip()

ADMIN_IDS = [8004582786, 6711324105]
ADMIN_NAMES = {
    8004582786: "Samandar",
    6711324105: "Mansur gey",
}

DB_PATH = os.getenv("DB_PATH", "faqatdacha.db")

SENT_ADMIN_MESSAGES: dict[str, dict[int, int]] = {}
PENDING_ADS: dict[str, dict] = {}


# ==================== MA'LUMOTLAR BAZASI ====================
def get_conn() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS dachas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                region TEXT NOT NULL,
                price INTEGER NOT NULL,
                capacity INTEGER NOT NULL,
                description TEXT NOT NULL,
                photo_id TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS market_ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                price TEXT NOT NULL,
                phone TEXT NOT NULL,
                photo_id TEXT
            )
        """)
        conn.commit()


def register_user(user_id: int, full_name: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, full_name) VALUES (?, ?)",
            (user_id, full_name),
        )
        conn.commit()


def add_dacha_db(
    name: str,
    region: str,
    price: int,
    capacity: int,
    description: str,
    photo_id: Optional[str],
) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO dachas (name, region, price, capacity, description, photo_id) VALUES (?, ?, ?, ?, ?, ?)",
            (name, region, price, capacity, description, photo_id),
        )
        conn.commit()


def get_dachas_db(max_price: Optional[int] = None) -> list[tuple]:
    with get_conn() as conn:
        if max_price is not None:
            return conn.execute(
                "SELECT id, name, region, price, capacity, description, photo_id FROM dachas WHERE price <= ? ORDER BY id DESC",
                (max_price,),
            ).fetchall()
        return conn.execute(
            "SELECT id, name, region, price, capacity, description, photo_id FROM dachas ORDER BY id DESC"
        ).fetchall()


def get_dacha_by_id(dacha_id: int) -> Optional[tuple]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT id, name, region, price, capacity, description, photo_id FROM dachas WHERE id = ?",
            (dacha_id,),
        ).fetchone()


def delete_dacha_db(dacha_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM dachas WHERE id = ?", (dacha_id,))
        conn.commit()


def add_market_ad_db(
    category: str,
    title: str,
    price: str,
    phone: str,
    photo_id: Optional[str],
) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO market_ads (category, title, price, phone, photo_id) VALUES (?, ?, ?, ?, ?)",
            (category, title, price, phone, photo_id),
        )
        conn.commit()


def get_market_ads_db(category: str) -> list[tuple]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT id, category, title, price, phone, photo_id FROM market_ads WHERE category = ? ORDER BY id DESC",
            (category,),
        ).fetchall()


def get_stats_db() -> tuple[int, int, int]:
    with get_conn() as conn:
        users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        dachas_count = conn.execute("SELECT COUNT(*) FROM dachas").fetchone()[0]
        ads_count = conn.execute("SELECT COUNT(*) FROM market_ads").fetchone()[0]
        return users_count, dachas_count, ads_count


# ==================== FILTR, OBUNA VA HOLATLAR ====================
class IsAdmin(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return event.from_user is not None and event.from_user.id in ADMIN_IDS


async def is_user_subscribed(bot: Bot, user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in (
            ChatMemberStatus.CREATOR,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.MEMBER,
        )
    except Exception as e:
        logging.warning("Obuna tekshiruvida xato (%s): %s", user_id, e)
        return False


def subscription_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Kanalga o'tish (@faqatdacha)", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ A'zo bo'ldim", callback_data="check_sub")],
        ]
    )


def mini_app_inline_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🌐 Mini App ochish", web_app=WebAppInfo(url=MINI_APP_URL))]
        ]
    )


class ForceSubscriptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        bot: Optional[Bot] = data.get("bot")

        if not user or not bot or user.id in ADMIN_IDS:
            return await handler(event, data)

        if isinstance(event, CallbackQuery) and event.data == "check_sub":
            return await handler(event, data)

        if await is_user_subscribed(bot, user.id):
            return await handler(event, data)

        text = (
            "<b>▫️ FAQATDACHA</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Botdan foydalanish uchun rasmiy kanalimizga a'zo bo'ling:\n\n"
            "• Yangi dachalar va maxsus narxlar\n"
            "• Uy va mashina e'lonlari\n"
            "• Tezkor xizmatlar\n\n"
            "A'zo bo'lgach <b>«✅ A'zo bo'ldim»</b> tugmasini bosing."
        )
        if isinstance(event, Message):
            await event.answer(text, reply_markup=subscription_kb())
        elif isinstance(event, CallbackQuery) and event.message:
            await event.message.answer(text, reply_markup=subscription_kb())
            await event.answer("Avval kanalga a'zo bo'ling!", show_alert=True)
        return None


class UserStates(StatesGroup):
    filter_price = State()
    book_date = State()
    book_phone = State()

    ad_category = State()
    ad_title = State()
    ad_price = State()
    ad_photo = State()
    ad_phone = State()

    taxi_from = State()
    taxi_to = State()
    taxi_passengers = State()
    taxi_phone = State()


class AdminStates(StatesGroup):
    dacha_name = State()
    dacha_region = State()
    dacha_price = State()
    dacha_capacity = State()
    dacha_desc = State()
    dacha_photo = State()


# ==================== TUGMALAR ====================
def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text="🌐 Mini Sayt"), KeyboardButton(text="🏡 Dacha bron qilish")],
        [KeyboardButton(text="💰 Narx bo'yicha dacha"), KeyboardButton(text="🚘 Uy va Mashina oldi-sotdi")],
        [KeyboardButton(text="🚕 Taksi xizmati"), KeyboardButton(text="📝 E'lon joylashtirish")],
        [KeyboardButton(text="📞 Aloqa")],
    ]
    if is_admin:
        keyboard.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="✖️ Bekor qilish")]],
        resize_keyboard=True,
    )


def contact_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Telefon raqamni yuborish", request_contact=True)],
            [KeyboardButton(text="✖️ Bekor qilish")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def skip_photo_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⏭ Rasmsiz davom etish")],
            [KeyboardButton(text="✖️ Bekor qilish")],
        ],
        resize_keyboard=True,
    )


# ==================== KANALGA CHIQARISH ====================
async def publish_ad_to_channel(bot: Bot, ad_data: dict) -> None:
    category_raw = str(ad_data.get("category", "E'lon"))
    hashtag = "#Uy" if category_raw == "Uy" else "#Mashina" if category_raw == "Mashina" else "#Elon"
    post_text = (
        f"<b>▫️ FAQATDACHA | {html.escape(category_raw)}</b> {hashtag}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"<b>{html.escape(str(ad_data.get('title', '')))}</b>\n"
        f"💵 Narxi: <b>{html.escape(str(ad_data.get('price', '')))}</b>\n"
        f"📞 Aloqa: <code>{html.escape(str(ad_data.get('phone', '')))}</code>"
    )
    photo_id = ad_data.get("photo_id")
    if photo_id:
        await bot.send_photo(chat_id=CHANNEL_ID, photo=photo_id, caption=post_text)
    else:
        await bot.send_message(chat_id=CHANNEL_ID, text=post_text)


async def publish_dacha_to_channel(
    bot: Bot,
    name: str,
    region: str,
    price: int,
    capacity: int,
    description: str,
    photo_id: Optional[str],
) -> None:
    post_text = (
        "<b>▫️ FAQATDACHA | DACHA</b> #Dacha\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"<b>🏡 {html.escape(name)}</b>\n"
        f"📍 Hudud: {html.escape(region)}\n"
        f"💵 Narxi: <b>{price:,} so'm</b> / sutka\n"
        f"👥 Sig'imi: {capacity} kishigacha\n"
        f"✨ Sharoitlar: {html.escape(description)}"
    )
    if photo_id:
        await bot.send_photo(chat_id=CHANNEL_ID, photo=photo_id, caption=post_text)
    else:
        await bot.send_message(chat_id=CHANNEL_ID, text=post_text)


# ==================== ADMIN SINXRON XABARLAR ====================
async def notify_admins(bot: Bot, request_id: str, text: str, is_ad_approval: bool = False) -> None:
    SENT_ADMIN_MESSAGES[request_id] = {}
    if is_ad_approval:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"ad_ok:{request_id}"),
                    InlineKeyboardButton(text="❌ Rad etish", callback_data=f"ad_no:{request_id}"),
                ]
            ]
        )
    else:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ Qabul qilish", callback_data=f"req_ok:{request_id}"),
                    InlineKeyboardButton(text="❌ Rad etish", callback_data=f"req_no:{request_id}"),
                ]
            ]
        )

    for admin_id in ADMIN_IDS:
        try:
            msg = await bot.send_message(chat_id=admin_id, text=text, reply_markup=kb)
            SENT_ADMIN_MESSAGES[request_id][admin_id] = msg.message_id
        except Exception as e:
            logging.error("Adminga (%s) xabar yuborilmadi: %s", admin_id, e)


# ==================== ROUTERLAR ====================
user_router = Router()
admin_router = Router()


@user_router.callback_query(F.data == "check_sub")
async def confirm_subscription(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    user = callback.from_user
    if not user:
        await callback.answer()
        return

    if not await is_user_subscribed(bot, user.id):
        await callback.answer("Siz hali @faqatdacha kanaliga a'zo bo'lmadingiz!", show_alert=True)
        return

    await state.clear()
    register_user(user.id, user.full_name)
    is_adm = user.id in ADMIN_IDS

    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer(
            "<b>▫️ FAQATDACHA</b>\n━━━━━━━━━━━━━━━━━━\nObuna tasdiqlandi!",
            reply_markup=mini_app_inline_kb(),
        )
        await callback.message.answer("Asosiy menyu:", reply_markup=main_menu(is_adm))
    await callback.answer("Obuna tasdiqlandi ✅")


@user_router.message(CommandStart())
@user_router.message(F.text == "✖️ Bekor qilish")
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if user:
        register_user(user.id, user.full_name)
    is_adm = bool(user and user.id in ADMIN_IDS)

    await message.answer(
        "<b>▫️ FAQATDACHA</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Dacha bron qilish, uy-joy/avto e'lonlari va taksi xizmati.",
        reply_markup=mini_app_inline_kb(),
    )
    await message.answer("Kerakli bo'limni tanlang:", reply_markup=main_menu(is_adm))


@user_router.message(F.text == "🌐 Mini Sayt")
async def open_mini_app_msg(message: Message) -> None:
    await message.answer(
        "<b>▫️ FAQATDACHA MINI SAYT</b>\n━━━━━━━━━━━━━━━━━━\nKatalog va bron oynasini ochish:",
        reply_markup=mini_app_inline_kb(),
    )


@user_router.message(F.web_app_data)
async def handle_web_app_data(message: Message, bot: Bot) -> None:
    if not message.web_app_data:
        return

    raw_data = message.web_app_data.data
    user = message.from_user
    full_name = html.escape(user.full_name if user else "Noma'lum")
    username = f"@{html.escape(user.username)}" if (user and user.username) else "yo'q"
    is_adm = bool(user and user.id in ADMIN_IDS)

    try:
        payload = json.loads(raw_data)
    except json.JSONDecodeError:
        payload = {"raw": raw_data}

    req_type = payload.get("type", "booking")
    req_id = uuid.uuid4().hex[:8]

    if req_type == "ad":
        category = str(payload.get("category", "Uy"))
        title = str(payload.get("title", ""))
        price = str(payload.get("price", ""))
        phone = str(payload.get("phone", "Kiritilmadi"))

        PENDING_ADS[req_id] = {
            "category": category,
            "title": title,
            "price": price,
            "phone": phone,
            "photo_id": None,
        }
        report = (
            "<b>📝 MINI SAYTDAN YANGI E'LON</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Bo'lim: <b>{html.escape(category)}</b>\n"
            f"Tavsif: {html.escape(title)}\n"
            f"Narx: <b>{html.escape(price)}</b>\n"
            f"Telefon: <code>{html.escape(phone)}</code>\n"
            f"Yuboruvchi: {full_name} ({username})"
        )
        await notify_admins(bot, req_id, report, is_ad_approval=True)
        await message.answer("✅ E'loningiz tekshiruvga yuborildi!", reply_markup=main_menu(is_adm))
    else:
        dacha_name = str(payload.get("dacha", "Dacha"))
        price_str = str(payload.get("price", ""))
        book_date = str(payload.get("date", "Ko'rsatilmadi"))
        phone = str(payload.get("phone", "Kiritilmadi"))

        report = (
            "<b>🏡 MINI SAYTDAN YANGI DACHA BRON</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Dacha: <b>{html.escape(dacha_name)}</b>\n"
            f"Narx: <b>{html.escape(price_str)}</b>\n"
            f"Sana: {html.escape(book_date)}\n"
            f"Telefon: <code>{html.escape(phone)}</code>\n"
            f"Mijoz: {full_name} ({username})"
        )
        await notify_admins(bot, req_id, report, is_ad_approval=False)
        await message.answer("✅ Bron arizangiz yuborildi!", reply_markup=main_menu(is_adm))


# -------------------- DACHA BO'LIMI --------------------
async def send_dacha_card(message: Message, row: tuple) -> None:
    d_id, name, region, price, capacity, desc, photo_id = row
    caption = (
        f"<b>🏡 {html.escape(name)}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📍 Hudud: {html.escape(region)}\n"
        f"💵 Narxi: <b>{price:,} so'm</b> / sutka\n"
        f"👥 Sig'imi: {capacity} kishigacha\n"
        f"✨ Sharoitlar: {html.escape(desc)}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📅 Bron qilish", callback_data=f"book_{d_id}")]]
    )
    if photo_id:
        await message.answer_photo(photo=photo_id, caption=caption, reply_markup=kb)
    else:
        await message.answer(text=caption, reply_markup=kb)


@user_router.message(F.text == "🏡 Dacha bron qilish")
async def show_all_dachas(message: Message) -> None:
    dachas = get_dachas_db()
    if not dachas:
        await message.answer("Hozircha bazaga dachalar kiritilmagan.")
        return
    for row in dachas:
        await send_dacha_card(message, row)


@user_router.message(F.text == "💰 Narx bo'yicha dacha")
async def filter_dacha_start(message: Message, state: FSMContext) -> None:
    await state.set_state(UserStates.filter_price)
    await message.answer("Maksimal sutkalik narxni kiriting (masalan: <code>2000000</code>):", reply_markup=cancel_kb())


@user_router.message(UserStates.filter_price)
async def filter_dacha_result(message: Message, state: FSMContext) -> None:
    digits = "".join(c for c in (message.text or "") if c.isdigit())
    if not digits:
        await message.answer("Faqat raqam kiriting:")
        return
    max_price = int(digits)
    await state.clear()
    is_adm = bool(message.from_user and message.from_user.id in ADMIN_IDS)
    dachas = get_dachas_db(max_price=max_price)
    if not dachas:
        await message.answer(f"<b>{max_price:,} so'm</b>gacha dacha topilmadi.", reply_markup=main_menu(is_adm))
        return
    await message.answer(f"<b>{max_price:,} so'm</b>gacha dachalar:", reply_markup=main_menu(is_adm))
    for row in dachas:
        await send_dacha_card(message, row)


@user_router.callback_query(F.data.startswith("book_"))
async def book_dacha_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message or not callback.data:
        await callback.answer()
        return
    dacha = get_dacha_by_id(int(callback.data.split("_")[1]))
    if not dacha:
        await callback.answer("Dacha topilmadi.", show_alert=True)
        return
    await state.update_data(dacha_name=dacha[1], dacha_price=dacha[3])
    await state.set_state(UserStates.book_date)
    await callback.message.answer(
        f"<b>🏡 {html.escape(dacha[1])}</b> uchun sana va kunlar sonini kiriting:",
        reply_markup=cancel_kb(),
    )
    await callback.answer()


@user_router.message(UserStates.book_date)
async def book_dacha_date(message: Message, state: FSMContext) -> None:
    await state.update_data(book_date=message.text or "")
    await state.set_state(UserStates.book_phone)
    await message.answer("Telefon raqamingizni yuboring:", reply_markup=contact_kb())


@user_router.message(UserStates.book_phone)
async def book_dacha_finish(message: Message, state: FSMContext, bot: Bot) -> None:
    phone = message.contact.phone_number if message.contact else (message.text or "Kiritilmadi")
    data = await state.get_data()
    await state.clear()
    user = message.from_user
    full_name = html.escape(user.full_name if user else "Noma'lum")
    username = f"@{html.escape(user.username)}" if (user and user.username) else "yo'q"
    req_id = uuid.uuid4().hex[:8]
    report = (
        "<b>🏡 YANGI DACHA BRON SO'ROVI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Dacha: <b>{html.escape(str(data.get('dacha_name', '')))}</b> ({int(data.get('dacha_price', 0)):,} so'm)\n"
        f"Sana: {html.escape(str(data.get('book_date', '')))}\n"
        f"Telefon: <code>{html.escape(phone)}</code>\n"
        f"Mijoz: {full_name} ({username})"
    )
    await notify_admins(bot, req_id, report, is_ad_approval=False)
    is_adm = bool(user and user.id in ADMIN_IDS)
    await message.answer("✅ Bron so'rovingiz qabul qilindi!", reply_markup=main_menu(is_adm))


# -------------------- OLDI-SOTDI VA E'LON --------------------
@user_router.message(F.text == "🚘 Uy va Mashina oldi-sotdi")
async def market_categories(message: Message) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🏠 Uylar", callback_data="mcat_Uy"),
                InlineKeyboardButton(text="🚗 Mashinalar", callback_data="mcat_Mashina"),
            ]
        ]
    )
    await message.answer("Qaysi bo'limdagi e'lonlarni ko'rmoqchisiz?", reply_markup=kb)


@user_router.callback_query(F.data.startswith("mcat_"))
async def show_market_category(callback: CallbackQuery) -> None:
    if not callback.message or not callback.data:
        await callback.answer()
        return
    cat = callback.data.split("_")[1]
    ads = get_market_ads_db(cat)
    if not ads:
        await callback.message.answer(f"<b>{html.escape(cat)}</b> bo'limida e'lonlar yo'q.")
        await callback.answer()
        return
    for _, category, title, price, phone, photo_id in ads:
        caption = (
            f"<b>[{html.escape(category)}] {html.escape(title)}</b>\n"
            f"💵 Narxi: <b>{html.escape(price)}</b>\n"
            f"📞 Aloqa: <code>{html.escape(phone)}</code>"
        )
        if photo_id:
            await callback.message.answer_photo(photo=photo_id, caption=caption)
        else:
            await callback.message.answer(caption)
    await callback.answer()


@user_router.message(F.text == "📝 E'lon joylashtirish")
async def create_ad_start(message: Message, state: FSMContext) -> None:
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏠 Uy"), KeyboardButton(text="🚗 Mashina")],
            [KeyboardButton(text="✖️ Bekor qilish")],
        ],
        resize_keyboard=True,
    )
    await state.set_state(UserStates.ad_category)
    await message.answer("Qaysi turdagi e'lon joylashtirmoqchisiz?", reply_markup=kb)


@user_router.message(UserStates.ad_category)
async def create_ad_cat(message: Message, state: FSMContext) -> None:
    text = message.text or ""
    category = "Uy" if "Uy" in text else "Mashina" if "Mashina" in text else None
    if not category:
        await message.answer("Tugmalardan birini tanlang: <b>🏠 Uy</b> yoki <b>🚗 Mashina</b>.")
        return
    await state.update_data(category=category)
    await state.set_state(UserStates.ad_title)
    await message.answer("E'lon matnini kiriting:", reply_markup=cancel_kb())


@user_router.message(UserStates.ad_title)
async def create_ad_title(message: Message, state: FSMContext) -> None:
    await state.update_data(title=message.text or "")
    await state.set_state(UserStates.ad_price)
    await message.answer("Narxini kiriting:")


@user_router.message(UserStates.ad_price)
async def create_ad_price(message: Message, state: FSMContext) -> None:
    await state.update_data(price=message.text or "")
    await state.set_state(UserStates.ad_photo)
    await message.answer("Rasm yuboring yoki «⏭ Rasmsiz davom etish» ni bosing:", reply_markup=skip_photo_kb())


@user_router.message(UserStates.ad_photo)
async def create_ad_photo(message: Message, state: FSMContext) -> None:
    photo_id = message.photo[-1].file_id if message.photo else None
    await state.update_data(photo_id=photo_id)
    await state.set_state(UserStates.ad_phone)
    await message.answer("Telefon raqamingizni yuboring:", reply_markup=contact_kb())


@user_router.message(UserStates.ad_phone)
async def create_ad_finish(message: Message, state: FSMContext, bot: Bot) -> None:
    phone = message.contact.phone_number if message.contact else (message.text or "Kiritilmadi")
    data = await state.get_data()
    await state.clear()
    req_id = uuid.uuid4().hex[:8]
    PENDING_ADS[req_id] = {
        "category": data.get("category", "Uy"),
        "title": data.get("title", ""),
        "price": data.get("price", ""),
        "phone": phone,
        "photo_id": data.get("photo_id"),
    }
    sender = html.escape(message.from_user.full_name if message.from_user else "Noma'lum")
    report = (
        "<b>📝 YANGI E'LON (Moderatsiya)</b>\n"
        f"Bo'lim: <b>{html.escape(str(PENDING_ADS[req_id]['category']))}</b>\n"
        f"Tavsif: {html.escape(str(PENDING_ADS[req_id]['title']))}\n"
        f"Narx: <b>{html.escape(str(PENDING_ADS[req_id]['price']))}</b>\n"
        f"Telefon: <code>{html.escape(phone)}</code>\n"
        f"Yuboruvchi: {sender}"
    )
    await notify_admins(bot, req_id, report, is_ad_approval=True)
    is_adm = bool(message.from_user and message.from_user.id in ADMIN_IDS)
    await message.answer("✅ E'loningiz tekshiruvga yuborildi!", reply_markup=main_menu(is_adm))


# -------------------- TAKSI VA ALOQA --------------------
@user_router.message(F.text == "🚕 Taksi xizmati")
async def taxi_start(message: Message, state: FSMContext) -> None:
    await state.set_state(UserStates.taxi_from)
    await message.answer("Qayerdan ketasiz?", reply_markup=cancel_kb())


@user_router.message(UserStates.taxi_from)
async def taxi_from(message: Message, state: FSMContext) -> None:
    loc = (
        f"Lokatsiya ({message.location.latitude}, {message.location.longitude})"
        if message.location
        else (message.text or "Ko'rsatilmadi")
    )
    await state.update_data(taxi_from=loc)
    await state.set_state(UserStates.taxi_to)
    await message.answer("Qayerga borasiz?")


@user_router.message(UserStates.taxi_to)
async def taxi_to(message: Message, state: FSMContext) -> None:
    await state.update_data(taxi_to=message.text or "")
    await state.set_state(UserStates.taxi_passengers)
    await message.answer("Nechta yo'lovchi bor?")


@user_router.message(UserStates.taxi_passengers)
async def taxi_passengers(message: Message, state: FSMContext) -> None:
    await state.update_data(passengers=message.text or "")
    await state.set_state(UserStates.taxi_phone)
    await message.answer("Telefon raqamingizni yuboring:", reply_markup=contact_kb())


@user_router.message(UserStates.taxi_phone)
async def taxi_finish(message: Message, state: FSMContext, bot: Bot) -> None:
    phone = message.contact.phone_number if message.contact else (message.text or "Kiritilmadi")
    data = await state.get_data()
    await state.clear()
    req_id = uuid.uuid4().hex[:8]
    sender = html.escape(message.from_user.full_name if message.from_user else "Noma'lum")
    report = (
        "<b>🚕 YANGI TAKSI BUYURTMASI</b>\n"
        f"Qayerdan: {html.escape(str(data.get('taxi_from', '')))}\n"
        f"Qayerga: {html.escape(str(data.get('taxi_to', '')))}\n"
        f"Yo'lovchi: {html.escape(str(data.get('passengers', '')))}\n"
        f"Telefon: <code>{html.escape(phone)}</code>\n"
        f"Mijoz: {sender}"
    )
    await notify_admins(bot, req_id, report, is_ad_approval=False)
    is_adm = bool(message.from_user and message.from_user.id in ADMIN_IDS)
    await message.answer("✅ Taksi buyurtmangiz qabul qilindi!", reply_markup=main_menu(is_adm))


@user_router.message(F.text == "📞 Aloqa")
async def contact_support(message: Message) -> None:
    await message.answer(
        f"<b>▫️ FAQATDACHA | ALOQA</b>\nKanal: {html.escape(CHANNEL_URL)}\nAdministrator: @admin_username"
    )


# ==================== ADMIN PANEL ====================
@admin_router.message(IsAdmin(), Command("admin"))
@admin_router.message(IsAdmin(), F.text == "⚙️ Admin panel")
async def admin_panel(message: Message) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Yangi dacha qo'shish", callback_data="adm_add_dacha")],
            [InlineKeyboardButton(text="🗑 Dachalarni o'chirish", callback_data="adm_del_dacha")],
            [InlineKeyboardButton(text="📊 Statistika", callback_data="adm_stats")],
        ]
    )
    user = message.from_user
    admin_label = ADMIN_NAMES.get(user.id, user.full_name) if user else "Admin"
    await message.answer(f"<b>⚙️ ADMIN PANEL</b>\nOperator: <b>{html.escape(admin_label)}</b>", reply_markup=kb)


@admin_router.callback_query(IsAdmin(), F.data == "adm_stats")
async def admin_stats(callback: CallbackQuery) -> None:
    if not callback.message:
        await callback.answer()
        return
    u, d, a = get_stats_db()
    await callback.message.answer(f"<b>📊 STATISTIKA</b>\nFoydalanuvchilar: <b>{u}</b>\nDachalar: <b>{d}</b>\nE'lonlar: <b>{a}</b>")
    await callback.answer()


@admin_router.callback_query(IsAdmin(), F.data == "adm_add_dacha")
async def adm_add_dacha_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        await callback.answer()
        return
    await state.set_state(AdminStates.dacha_name)
    await callback.message.answer("Dacha nomini kiriting:", reply_markup=cancel_kb())
    await callback.answer()


@admin_router.message(IsAdmin(), AdminStates.dacha_name)
async def adm_dacha_name(message: Message, state: FSMContext) -> None:
    await state.update_data(name=message.text or "")
    await state.set_state(AdminStates.dacha_region)
    await message.answer("Hududni kiriting:")


@admin_router.message(IsAdmin(), AdminStates.dacha_region)
async def adm_dacha_region(message: Message, state: FSMContext) -> None:
    await state.update_data(region=message.text or "")
    await state.set_state(AdminStates.dacha_price)
    await message.answer("Sutkalik narxini kiriting:")


@admin_router.message(IsAdmin(), AdminStates.dacha_price)
async def adm_dacha_price(message: Message, state: FSMContext) -> None:
    digits = "".join(c for c in (message.text or "") if c.isdigit())
    if not digits:
        await message.answer("Faqat raqam kiriting:")
        return
    await state.update_data(price=int(digits))
    await state.set_state(AdminStates.dacha_capacity)
    await message.answer("Sig'imini kiriting:")


@admin_router.message(IsAdmin(), AdminStates.dacha_capacity)
async def adm_dacha_capacity(message: Message, state: FSMContext) -> None:
    digits = "".join(c for c in (message.text or "") if c.isdigit())
    if not digits:
        await message.answer("Faqat raqam kiriting:")
        return
    await state.update_data(capacity=int(digits))
    await state.set_state(AdminStates.dacha_desc)
    await message.answer("Sharoitlar va tavsifni kiriting:")


@admin_router.message(IsAdmin(), AdminStates.dacha_desc)
async def adm_dacha_desc(message: Message, state: FSMContext) -> None:
    await state.update_data(description=message.text or "")
    await state.set_state(AdminStates.dacha_photo)
    await message.answer("Rasm yuboring yoki «⏭ Rasmsiz davom etish» ni bosing:", reply_markup=skip_photo_kb())


@admin_router.message(IsAdmin(), AdminStates.dacha_photo)
async def adm_dacha_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    photo_id = message.photo[-1].file_id if message.photo else None
    data = await state.get_data()
    await state.clear()
    name = str(data.get("name", ""))
    region = str(data.get("region", ""))
    price = int(data.get("price", 0))
    capacity = int(data.get("capacity", 0))
    desc = str(data.get("description", ""))
    add_dacha_db(name, region, price, capacity, desc, photo_id)
    try:
        await publish_dacha_to_channel(bot, name, region, price, capacity, desc, photo_id)
        status = "va kanalga chiqarildi!"
    except Exception as e:
        logging.error("Kanalga dacha chiqarishda xato: %s", e)
        status = "(kanalga yuborishda xato)"
    await message.answer(f"✅ <b>{html.escape(name)}</b> qo'shildi {status}", reply_markup=main_menu(True))


@admin_router.callback_query(IsAdmin(), F.data == "adm_del_dacha")
async def adm_del_dacha_list(callback: CallbackQuery) -> None:
    if not callback.message:
        await callback.answer()
        return
    dachas = get_dachas_db()
    if not dachas:
        await callback.message.answer("Dachalar yo'q.")
        await callback.answer()
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=f"🗑 {r[1]}", callback_data=f"del_d:{r[0]}")] for r in dachas]
    )
    await callback.message.answer("Qaysi dachani o'chirasiz?", reply_markup=kb)
    await callback.answer()


@admin_router.callback_query(IsAdmin(), F.data.startswith("del_d:"))
async def adm_del_dacha_confirm(callback: CallbackQuery) -> None:
    if not callback.data:
        await callback.answer()
        return
    delete_dacha_db(int(callback.data.split(":")[1]))
    if callback.message:
        await callback.message.edit_text("✅ Dacha o'chirildi.")
    await callback.answer("O'chirildi ✅")


async def sync_admin_messages(bot: Bot, req_id: str, suffix: str) -> None:
    for adm_id, msg_id in SENT_ADMIN_MESSAGES.pop(req_id, {}).items():
        try:
            await bot.edit_message_reply_markup(chat_id=adm_id, message_id=msg_id, reply_markup=None)
            await bot.send_message(chat_id=adm_id, text=suffix, reply_to_message_id=msg_id)
        except Exception as e:
            logging.warning("Admin (%s) xabarini yangilashda xato: %s", adm_id, e)


@admin_router.callback_query(IsAdmin(), F.data.startswith("req_ok:") | F.data.startswith("req_no:"))
async def handle_request_action(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.data or not callback.from_user:
        await callback.answer()
        return
    action, req_id = callback.data.split(":", 1)
    admin_name = ADMIN_NAMES.get(callback.from_user.id, callback.from_user.full_name)
    text = f"✅ Qabul qildi: <b>{html.escape(admin_name)}</b>" if action == "req_ok" else f"❌ Rad etdi: <b>{html.escape(admin_name)}</b>"
    await sync_admin_messages(bot, req_id, text)
    await callback.answer("Yangilandi")


@admin_router.callback_query(IsAdmin(), F.data.startswith("ad_ok:") | F.data.startswith("ad_no:"))
async def handle_ad_action(callback: CallbackQuery, bot: Bot) -> None:
    if not callback.data or not callback.from_user:
        await callback.answer()
        return
    action, req_id = callback.data.split(":", 1)
    admin_name = ADMIN_NAMES.get(callback.from_user.id, callback.from_user.full_name)
    ad_data = PENDING_ADS.pop(req_id, None)
    if not ad_data:
        await callback.answer("Allaqaachon ko'rib chiqilgan.", show_alert=True)
        return
    if action == "ad_ok":
        add_market_ad_db(ad_data["category"], ad_data["title"], ad_data["price"], ad_data["phone"], ad_data.get("photo_id"))
        try:
            await publish_ad_to_channel(bot, ad_data)
            text = f"✅ Tasdiqladi va kanalga chiqardi: <b>{html.escape(admin_name)}</b>"
        except Exception as e:
            logging.error("Kanalga e'lon chiqarishda xato: %s", e)
            text = f"✅ Bazaga qo'shildi ({html.escape(admin_name)}), kanalda xato!"
    else:
        text = f"❌ Rad etdi: <b>{html.escape(admin_name)}</b>"
    await sync_admin_messages(bot, req_id, text)
    await callback.answer("Bajarildi ✅")


# ==================== ISHGA TUSHIRISH ====================
async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable o'rnatilmagan!")
    init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.message.middleware(ForceSubscriptionMiddleware())
    dp.callback_query.middleware(ForceSubscriptionMiddleware())
    dp.include_router(admin_router)
    dp.include_router(user_router)
    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Mini App", web_app=WebAppInfo(url=MINI_APP_URL)))
    except Exception as e:
        logging.warning("Menu button xatosi: %s", e)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())