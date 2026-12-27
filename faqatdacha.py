import asyncio
import html
import json
import logging
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from aiohttp import web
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
DB_PATH = os.getenv("DB_PATH", "faqatdacha.db")

ADMIN_IDS = [8004582786, 6711324105]
ADMIN_NAMES = {
    8004582786: "Samandar",
    6711324105: "Mansur gey",
}

SENT_ADMIN_MESSAGES: dict[str, dict[int, int]] = {}
PENDING_ADS: dict[str, dict] = {}


# ==================== BAZA ====================
def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT
            )
        """)
        conn.execute("""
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
        conn.execute("""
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
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, full_name) VALUES (?, ?)",
            (user_id, full_name),
        )
        conn.commit()


def add_dacha(
    name: str,
    region: str,
    price: int,
    capacity: int,
    description: str,
    photo_id: Optional[str],
) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO dachas (name, region, price, capacity, description, photo_id) VALUES (?, ?, ?, ?, ?, ?)",
            (name, region, price, capacity, description, photo_id),
        )
        conn.commit()


def list_dachas(max_price: Optional[int] = None) -> list[tuple]:
    with sqlite3.connect(DB_PATH) as conn:
        if max_price is not None:
            return conn.execute(
                "SELECT id, name, region, price, capacity, description, photo_id FROM dachas WHERE price <= ? ORDER BY id DESC",
                (max_price,),
            ).fetchall()
        return conn.execute(
            "SELECT id, name, region, price, capacity, description, photo_id FROM dachas ORDER BY id DESC"
        ).fetchall()


def get_dacha(dacha_id: int) -> Optional[tuple]:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute(
            "SELECT id, name, region, price, capacity, description, photo_id FROM dachas WHERE id = ?",
            (dacha_id,),
        ).fetchone()


def remove_dacha(dacha_id: int) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM dachas WHERE id = ?", (dacha_id,))
        conn.commit()


def add_market_ad(
    category: str,
    title: str,
    price: str,
    phone: str,
    photo_id: Optional[str],
) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO market_ads (category, title, price, phone, photo_id) VALUES (?, ?, ?, ?, ?)",
            (category, title, price, phone, photo_id),
        )
        conn.commit()


def list_market_ads(category: str) -> list[tuple]:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute(
            "SELECT id, category, title, price, phone, photo_id FROM market_ads WHERE category = ? ORDER BY id DESC",
            (category,),
        ).fetchall()


def stats_counts() -> tuple[int, int, int]:
    with sqlite3.connect(DB_PATH) as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        dachas = conn.execute("SELECT COUNT(*) FROM dachas").fetchone()[0]
        ads = conn.execute("SELECT COUNT(*) FROM market_ads").fetchone()[0]
        return users, dachas, ads


# ==================== FILTR, OBUNA VA HOLATLAR ====================
class AdminFilter(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return event.from_user is not None and event.from_user.id in ADMIN_IDS


async def check_sub(bot: Bot, user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status in (
            ChatMemberStatus.CREATOR,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.MEMBER,
        )
    except Exception as exc:
        logging.warning("Obuna tekshiruvida xato (%s): %s", user_id, exc)
        return False


class SubMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        bot: Optional[Bot] = data.get("bot")
        if not user or not bot or user.id in ADMIN_IDS:
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == "check_sub":
            return await handler(event, data)
        if await check_sub(bot, user.id):
            return await handler(event, data)

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📢 Kanalga o'tish", url=CHANNEL_URL)],
                [InlineKeyboardButton(text="✅ A'zo bo'ldim", callback_data="check_sub")],
            ]
        )
        text = (
            "<b>▫️ FAQATDACHA</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Botdan foydalanish uchun <b>@faqatdacha</b> kanaliga a'zo bo'ling."
        )
        if isinstance(event, Message):
            await event.answer(text, reply_markup=kb)
        elif isinstance(event, CallbackQuery) and event.message:
            await event.message.answer(text, reply_markup=kb)
            await event.answer("Avval kanalga a'zo bo'ling!", show_alert=True)
        return None


class UserFlow(StatesGroup):
    filter_price = State()
    book_date = State()
    book_phone = State()
    ad_cat = State()
    ad_title = State()
    ad_price = State()
    ad_photo = State()
    ad_phone = State()
    taxi_from = State()
    taxi_to = State()
    taxi_pax = State()
    taxi_phone = State()


class AdminFlow(StatesGroup):
    name = State()
    region = State()
    price = State()
    capacity = State()
    desc = State()
    photo = State()


# ==================== KLAVIATURALAR ====================
def main_kb(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="🌐 Mini Sayt"), KeyboardButton(text="🏡 Dacha bron qilish")],
        [KeyboardButton(text="💰 Narx bo'yicha dacha"), KeyboardButton(text="🚘 Uy va Mashina oldi-sotdi")],
        [KeyboardButton(text="🚕 Taksi xizmati"), KeyboardButton(text="📝 E'lon joylashtirish")],
        [KeyboardButton(text="📞 Aloqa")],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="✖️ Bekor qilish")]], resize_keyboard=True)


def phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)],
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


def app_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🌐 Mini App", web_app=WebAppInfo(url=MINI_APP_URL))]]
    )


# ==================== KANAL VA ADMIN BILDIRISHNOMALARI ====================
async def post_dacha_channel(bot: Bot, name: str, region: str, price: int, cap: int, desc: str, photo_id: Optional[str]) -> None:
    caption = (
        "<b>▫️ FAQATDACHA | DACHA</b> #Dacha\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"<b>🏡 {html.escape(name)}</b>\n"
        f"📍 Hudud: {html.escape(region)}\n"
        f"💵 Narx: <b>{price:,} so'm</b> / sutka\n"
        f"👥 Sig'imi: {cap} kishigacha\n"
        f"✨ {html.escape(desc)}"
    )
    if photo_id:
        await bot.send_photo(CHANNEL_ID, photo_id, caption=caption)
    else:
        await bot.send_message(CHANNEL_ID, caption)


async def post_ad_channel(bot: Bot, ad: dict) -> None:
    cat = str(ad.get("category", "E'lon"))
    tag = "#Uy" if cat == "Uy" else "#Mashina" if cat == "Mashina" else "#Elon"
    text = (
        f"<b>▫️ FAQATDACHA | {html.escape(cat)}</b> {tag}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"<b>{html.escape(str(ad.get('title', '')))}</b>\n"
        f"💵 Narx: <b>{html.escape(str(ad.get('price', '')))}</b>\n"
        f"📞 Aloqa: <code>{html.escape(str(ad.get('phone', '')))}</code>"
    )
    if ad.get("photo_id"):
        await bot.send_photo(CHANNEL_ID, ad["photo_id"], caption=text)
    else:
        await bot.send_message(CHANNEL_ID, text)


async def send_to_admins(bot: Bot, req_id: str, text: str, for_ad: bool = False) -> None:
    SENT_ADMIN_MESSAGES[req_id] = {}
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Tasdiqlash" if for_ad else "✅ Qabul qilish",
                    callback_data=f"{'ad_ok' if for_ad else 'req_ok'}:{req_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Rad etish",
                    callback_data=f"{'ad_no' if for_ad else 'req_no'}:{req_id}",
                ),
            ]
        ]
    )
    for admin_id in ADMIN_IDS:
        try:
            msg = await bot.send_message(admin_id, text, reply_markup=kb)
            SENT_ADMIN_MESSAGES[req_id][admin_id] = msg.message_id
        except Exception as exc:
            logging.error("Adminga yuborilmadi (%s): %s", admin_id, exc)


async def sync_admin_cards(bot: Bot, req_id: str, status_html: str) -> None:
    for admin_id, msg_id in SENT_ADMIN_MESSAGES.pop(req_id, {}).items():
        try:
            await bot.edit_message_reply_markup(admin_id, msg_id, reply_markup=None)
            await bot.send_message(admin_id, status_html, reply_to_message_id=msg_id)
        except Exception as exc:
            logging.warning("Admin xabari yangilanmadi (%s): %s", admin_id, exc)


# ==================== ROUTERLAR ====================
users_router = Router()
admins_router = Router()


@users_router.callback_query(F.data == "check_sub")
async def on_check_sub(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not cb.from_user:
        await cb.answer()
        return
    if not await check_sub(bot, cb.from_user.id):
        await cb.answer("Avval @faqatdacha kanaliga a'zo bo'ling!", show_alert=True)
        return
    await state.clear()
    register_user(cb.from_user.id, cb.from_user.full_name)
    is_adm = cb.from_user.id in ADMIN_IDS
    if cb.message:
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.message.answer("Obuna tasdiqlandi!", reply_markup=app_kb())
        await cb.message.answer("Asosiy menyu:", reply_markup=main_kb(is_adm))
    await cb.answer("Tasdiqlandi ✅")


@users_router.message(CommandStart())
@users_router.message(F.text == "✖️ Bekor qilish")
async def on_start(msg: Message, state: FSMContext) -> None:
    await state.clear()
    user = msg.from_user
    if user:
        register_user(user.id, user.full_name)
    is_adm = bool(user and user.id in ADMIN_IDS)
    await msg.answer(
        "<b>▫️ FAQATDACHA</b>\n━━━━━━━━━━━━━━━━━━\nDacha bron, uy/mashina e'lonlari va taksi.",
        reply_markup=app_kb(),
    )
    await msg.answer("Bo'limni tanlang:", reply_markup=main_kb(is_adm))


@users_router.message(F.text == "🌐 Mini Sayt")
async def on_mini_app(msg: Message) -> None:
    await msg.answer("Mini ilovani oching:", reply_markup=app_kb())


@users_router.message(F.web_app_data)
async def on_webapp_data(msg: Message, bot: Bot) -> None:
    if not msg.web_app_data:
        return
    try:
        data = json.loads(msg.web_app_data.data)
    except json.JSONDecodeError:
        data = {"type": "booking", "dacha": msg.web_app_data.data}

    user = msg.from_user
    who = f"{html.escape(user.full_name if user else 'Mijoz')} (@{html.escape(user.username) if user and user.username else 'yoq'})"
    is_adm = bool(user and user.id in ADMIN_IDS)
    req_id = uuid.uuid4().hex[:8]

    if data.get("type") == "ad":
        ad = {
            "category": str(data.get("category", "Uy")),
            "title": str(data.get("title", "")),
            "price": str(data.get("price", "")),
            "phone": str(data.get("phone", "")),
            "photo_id": None,
        }
        PENDING_ADS[req_id] = ad
        report = (
            "<b>📝 MINI APP E'LON</b>\n"
            f"Bo'lim: <b>{html.escape(ad['category'])}</b>\n"
            f"Tavsif: {html.escape(ad['title'])}\n"
            f"Narx: <b>{html.escape(ad['price'])}</b>\n"
            f"Tel: <code>{html.escape(ad['phone'])}</code>\n"
            f"Kimdan: {who}"
        )
        await send_to_admins(bot, req_id, report, for_ad=True)
        await msg.answer("✅ E'loningiz yuborildi!", reply_markup=main_kb(is_adm))
    else:
        report = (
            "<b>🏡 MINI APP BRON</b>\n"
            f"Dacha: <b>{html.escape(str(data.get('dacha', 'Dacha')))}</b>\n"
            f"Narx: <b>{html.escape(str(data.get('price', '')))}</b>\n"
            f"Sana: {html.escape(str(data.get('date', '')))}\n"
            f"Tel: <code>{html.escape(str(data.get('phone', '')))}</code>\n"
            f"Kimdan: {who}"
        )
        await send_to_admins(bot, req_id, report, for_ad=False)
        await msg.answer("✅ Bron arizangiz yuborildi!", reply_markup=main_kb(is_adm))


async def send_dacha(msg: Message, row: tuple) -> None:
    d_id, name, region, price, cap, desc, photo_id = row
    caption = (
        f"<b>🏡 {html.escape(name)}</b>\n"
        f"📍 {html.escape(region)} • 👥 {cap} kishi\n"
        f"💵 <b>{price:,} so'm</b> / sutka\n"
        f"✨ {html.escape(desc)}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📅 Bron qilish", callback_data=f"book_{d_id}")]]
    )
    if photo_id:
        await msg.answer_photo(photo_id, caption=caption, reply_markup=kb)
    else:
        await msg.answer(caption, reply_markup=kb)


@users_router.message(F.text == "🏡 Dacha bron qilish")
async def on_dachas(msg: Message) -> None:
    rows = list_dachas()
    if not rows:
        await msg.answer("Hozircha dachalar yo'q.")
        return
    for r in rows:
        await send_dacha(msg, r)


@users_router.message(F.text == "💰 Narx bo'yicha dacha")
async def on_filter_start(msg: Message, state: FSMContext) -> None:
    await state.set_state(UserFlow.filter_price)
    await msg.answer("Maksimal narxni kiriting (so'mda):", reply_markup=cancel_kb())


@users_router.message(UserFlow.filter_price)
async def on_filter_done(msg: Message, state: FSMContext) -> None:
    digits = "".join(ch for ch in (msg.text or "") if ch.isdigit())
    if not digits:
        await msg.answer("Faqat raqam kiriting:")
        return
    max_p = int(digits)
    await state.clear()
    is_adm = bool(msg.from_user and msg.from_user.id in ADMIN_IDS)
    rows = list_dachas(max_p)
    if not rows:
        await msg.answer(f"{max_p:,} so'mgacha dacha topilmadi.", reply_markup=main_kb(is_adm))
        return
    await msg.answer(f"{max_p:,} so'mgacha dachalar:", reply_markup=main_kb(is_adm))
    for r in rows:
        await send_dacha(msg, r)


@users_router.callback_query(F.data.startswith("book_"))
async def on_book_start(cb: CallbackQuery, state: FSMContext) -> None:
    if not cb.message or not cb.data:
        await cb.answer()
        return
    dacha = get_dacha(int(cb.data.split("_")[1]))
    if not dacha:
        await cb.answer("Topilmadi", show_alert=True)
        return
    await state.update_data(dacha_name=dacha[1], dacha_price=dacha[3])
    await state.set_state(UserFlow.book_date)
    await cb.message.answer(f"<b>{html.escape(dacha[1])}</b> uchun sana va kun:", reply_markup=cancel_kb())
    await cb.answer()


@users_router.message(UserFlow.book_date)
async def on_book_date(msg: Message, state: FSMContext) -> None:
    await state.update_data(book_date=msg.text or "")
    await state.set_state(UserFlow.book_phone)
    await msg.answer("Telefon raqamingiz:", reply_markup=phone_kb())


@users_router.message(UserFlow.book_phone)
async def on_book_done(msg: Message, state: FSMContext, bot: Bot) -> None:
    phone = msg.contact.phone_number if msg.contact else (msg.text or "")
    data = await state.get_data()
    await state.clear()
    user = msg.from_user
    who = f"{html.escape(user.full_name if user else 'Mijoz')}"
    req_id = uuid.uuid4().hex[:8]
    report = (
        "<b>🏡 YANGI BRON</b>\n"
        f"Dacha: <b>{html.escape(str(data.get('dacha_name', '')))}</b>\n"
        f"Sana: {html.escape(str(data.get('book_date', '')))}\n"
        f"Tel: <code>{html.escape(phone)}</code>\n"
        f"Mijoz: {who}"
    )
    await send_to_admins(bot, req_id, report, for_ad=False)
    is_adm = bool(user and user.id in ADMIN_IDS)
    await msg.answer("✅ Bron yuborildi!", reply_markup=main_kb(is_adm))


@users_router.message(F.text == "🚘 Uy va Mashina oldi-sotdi")
async def on_market(msg: Message) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🏠 Uylar", callback_data="mcat_Uy"),
                InlineKeyboardButton(text="🚗 Mashinalar", callback_data="mcat_Mashina"),
            ]
        ]
    )
    await msg.answer("Bo'limni tanlang:", reply_markup=kb)


@users_router.callback_query(F.data.startswith("mcat_"))
async def on_market_list(cb: CallbackQuery) -> None:
    if not cb.message or not cb.data:
        await cb.answer()
        return
    cat = cb.data.split("_")[1]
    ads = list_market_ads(cat)
    if not ads:
        await cb.message.answer(f"{html.escape(cat)} bo'limida e'lonlar yo'q.")
        await cb.answer()
        return
    for _, c, title, price, phone, photo_id in ads:
        caption = f"<b>[{html.escape(c)}] {html.escape(title)}</b>\n💵 {html.escape(price)}\n📞 <code>{html.escape(phone)}</code>"
        if photo_id:
            await cb.message.answer_photo(photo_id, caption=caption)
        else:
            await cb.message.answer(caption)
    await cb.answer()


@users_router.message(F.text == "📝 E'lon joylashtirish")
async def on_ad_start(msg: Message, state: FSMContext) -> None:
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🏠 Uy"), KeyboardButton(text="🚗 Mashina")], [KeyboardButton(text="✖️ Bekor qilish")]],
        resize_keyboard=True,
    )
    await state.set_state(UserFlow.ad_cat)
    await msg.answer("E'lon turi:", reply_markup=kb)


@users_router.message(UserFlow.ad_cat)
async def on_ad_cat(msg: Message, state: FSMContext) -> None:
    t = msg.text or ""
    cat = "Uy" if "Uy" in t else "Mashina" if "Mashina" in t else None
    if not cat:
        await msg.answer("Uy yoki Mashina tanlang.")
        return
    await state.update_data(category=cat)
    await state.set_state(UserFlow.ad_title)
    await msg.answer("Tavsif kiriting:", reply_markup=cancel_kb())


@users_router.message(UserFlow.ad_title)
async def on_ad_title(msg: Message, state: FSMContext) -> None:
    await state.update_data(title=msg.text or "")
    await state.set_state(UserFlow.ad_price)
    await msg.answer("Narx kiriting:")


@users_router.message(UserFlow.ad_price)
async def on_ad_price(msg: Message, state: FSMContext) -> None:
    await state.update_data(price=msg.text or "")
    await state.set_state(UserFlow.ad_photo)
    await msg.answer("Rasm yuboring yoki o'tkazing:", reply_markup=skip_photo_kb())


@users_router.message(UserFlow.ad_photo)
async def on_ad_photo(msg: Message, state: FSMContext) -> None:
    photo_id = msg.photo[-1].file_id if msg.photo else None
    await state.update_data(photo_id=photo_id)
    await state.set_state(UserFlow.ad_phone)
    await msg.answer("Telefon raqamingiz:", reply_markup=phone_kb())


@users_router.message(UserFlow.ad_phone)
async def on_ad_done(msg: Message, state: FSMContext, bot: Bot) -> None:
    phone = msg.contact.phone_number if msg.contact else (msg.text or "")
    data = await state.get_data()
    await state.clear()
    ad = {
        "category": data.get("category", "Uy"),
        "title": data.get("title", ""),
        "price": data.get("price", ""),
        "phone": phone,
        "photo_id": data.get("photo_id"),
    }
    req_id = uuid.uuid4().hex[:8]
    PENDING_ADS[req_id] = ad
    report = (
        "<b>📝 YANGI E'LON</b>\n"
        f"Bo'lim: <b>{html.escape(str(ad['category']))}</b>\n"
        f"Tavsif: {html.escape(str(ad['title']))}\n"
        f"Narx: <b>{html.escape(str(ad['price']))}</b>\n"
        f"Tel: <code>{html.escape(phone)}</code>"
    )
    await send_to_admins(bot, req_id, report, for_ad=True)
    is_adm = bool(msg.from_user and msg.from_user.id in ADMIN_IDS)
    await msg.answer("✅ E'lon moderatsiyaga yuborildi!", reply_markup=main_kb(is_adm))


@users_router.message(F.text == "🚕 Taksi xizmati")
async def on_taxi_start(msg: Message, state: FSMContext) -> None:
    await state.set_state(UserFlow.taxi_from)
    await msg.answer("Qayerdan?", reply_markup=cancel_kb())


@users_router.message(UserFlow.taxi_from)
async def on_taxi_from(msg: Message, state: FSMContext) -> None:
    loc = f"Lokatsiya ({msg.location.latitude}, {msg.location.longitude})" if msg.location else (msg.text or "")
    await state.update_data(taxi_from=loc)
    await state.set_state(UserFlow.taxi_to)
    await msg.answer("Qayerga?")


@users_router.message(UserFlow.taxi_to)
async def on_taxi_to(msg: Message, state: FSMContext) -> None:
    await state.update_data(taxi_to=msg.text or "")
    await state.set_state(UserFlow.taxi_pax)
    await msg.answer("Yo'lovchilar soni:")


@users_router.message(UserFlow.taxi_pax)
async def on_taxi_pax(msg: Message, state: FSMContext) -> None:
    await state.update_data(pax=msg.text or "")
    await state.set_state(UserFlow.taxi_phone)
    await msg.answer("Telefon raqamingiz:", reply_markup=phone_kb())


@users_router.message(UserFlow.taxi_phone)
async def on_taxi_done(msg: Message, state: FSMContext, bot: Bot) -> None:
    phone = msg.contact.phone_number if msg.contact else (msg.text or "")
    data = await state.get_data()
    await state.clear()
    req_id = uuid.uuid4().hex[:8]
    report = (
        "<b>🚕 TAKSI BUYURTMA</b>\n"
        f"Qayerdan: {html.escape(str(data.get('taxi_from', '')))}\n"
        f"Qayerga: {html.escape(str(data.get('taxi_to', '')))}\n"
        f"Yo'lovchi: {html.escape(str(data.get('pax', '')))}\n"
        f"Tel: <code>{html.escape(phone)}</code>"
    )
    await send_to_admins(bot, req_id, report, for_ad=False)
    is_adm = bool(msg.from_user and msg.from_user.id in ADMIN_IDS)
    await msg.answer("✅ Buyurtma yuborildi!", reply_markup=main_kb(is_adm))


@users_router.message(F.text == "📞 Aloqa")
async def on_contact(msg: Message) -> None:
    await msg.answer(f"Kanal: {html.escape(CHANNEL_URL)}\nAdmin: @admin_username")


# ==================== ADMIN ROUTER ====================
@admins_router.message(AdminFilter(), Command("admin"))
@admins_router.message(AdminFilter(), F.text == "⚙️ Admin panel")
async def on_admin(msg: Message) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Dacha qo'shish", callback_data="adm_add")],
            [InlineKeyboardButton(text="🗑 Dacha o'chirish", callback_data="adm_del")],
            [InlineKeyboardButton(text="📊 Statistika", callback_data="adm_stats")],
        ]
    )
    await msg.answer("<b>⚙️ ADMIN PANEL</b>", reply_markup=kb)


@admins_router.callback_query(AdminFilter(), F.data == "adm_stats")
async def on_stats(cb: CallbackQuery) -> None:
    if cb.message:
        u, d, a = stats_counts()
        await cb.message.answer(f"Users: <b>{u}</b>\nDachalar: <b>{d}</b>\nE'lonlar: <b>{a}</b>")
    await cb.answer()


@admins_router.callback_query(AdminFilter(), F.data == "adm_add")
async def on_add_start(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.message:
        await state.set_state(AdminFlow.name)
        await cb.message.answer("Dacha nomi:", reply_markup=cancel_kb())
    await cb.answer()


@admins_router.message(AdminFilter(), AdminFlow.name)
async def on_add_name(msg: Message, state: FSMContext) -> None:
    await state.update_data(name=msg.text or "")
    await state.set_state(AdminFlow.region)
    await msg.answer("Hudud:")


@admins_router.message(AdminFilter(), AdminFlow.region)
async def on_add_region(msg: Message, state: FSMContext) -> None:
    await state.update_data(region=msg.text or "")
    await state.set_state(AdminFlow.price)
    await msg.answer("Narx (so'm):")


@admins_router.message(AdminFilter(), AdminFlow.price)
async def on_add_price(msg: Message, state: FSMContext) -> None:
    digits = "".join(ch for ch in (msg.text or "") if ch.isdigit())
    if not digits:
        await msg.answer("Faqat raqam:")
        return
    await state.update_data(price=int(digits))
    await state.set_state(AdminFlow.capacity)
    await msg.answer("Sig'imi:")


@admins_router.message(AdminFilter(), AdminFlow.capacity)
async def on_add_cap(msg: Message, state: FSMContext) -> None:
    digits = "".join(ch for ch in (msg.text or "") if ch.isdigit())
    if not digits:
        await msg.answer("Faqat raqam:")
        return
    await state.update_data(capacity=int(digits))
    await state.set_state(AdminFlow.desc)
    await msg.answer("Tavsif:")


@admins_router.message(AdminFilter(), AdminFlow.desc)
async def on_add_desc(msg: Message, state: FSMContext) -> None:
    await state.update_data(desc=msg.text or "")
    await state.set_state(AdminFlow.photo)
    await msg.answer("Rasm yuboring:", reply_markup=skip_photo_kb())


@admins_router.message(AdminFilter(), AdminFlow.photo)
async def on_add_done(msg: Message, state: FSMContext, bot: Bot) -> None:
    photo_id = msg.photo[-1].file_id if msg.photo else None
    d = await state.get_data()
    await state.clear()
    name = str(d.get("name", ""))
    region = str(d.get("region", ""))
    price = int(d.get("price", 0))
    cap = int(d.get("capacity", 0))
    desc = str(d.get("desc", ""))
    add_dacha(name, region, price, cap, desc, photo_id)
    try:
        await post_dacha_channel(bot, name, region, price, cap, desc, photo_id)
        note = "va kanalga chiqarildi!"
    except Exception as exc:
        logging.error("Kanalga chiqarishda xato: %s", exc)
        note = "(kanalga yuborishda xato)"
    await msg.answer(f"✅ <b>{html.escape(name)}</b> qo'shildi {note}", reply_markup=main_kb(True))


@admins_router.callback_query(AdminFilter(), F.data == "adm_del")
async def on_del_list(cb: CallbackQuery) -> None:
    if not cb.message:
        await cb.answer()
        return
    rows = list_dachas()
    if not rows:
        await cb.message.answer("Dachalar yo'q.")
        await cb.answer()
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=f"🗑 {r[1]}", callback_data=f"del_{r[0]}")] for r in rows]
    )
    await cb.message.answer("O'chirish uchun tanlang:", reply_markup=kb)
    await cb.answer()


@admins_router.callback_query(AdminFilter(), F.data.startswith("del_"))
async def on_del_done(cb: CallbackQuery) -> None:
    if cb.data:
        remove_dacha(int(cb.data.split("_")[1]))
    if cb.message:
        await cb.message.edit_text("✅ O'chirildi.")
    await cb.answer()


@admins_router.callback_query(AdminFilter(), F.data.startswith("req_ok:") | F.data.startswith("req_no:"))
async def on_req_action(cb: CallbackQuery, bot: Bot) -> None:
    if not cb.data or not cb.from_user:
        await cb.answer()
        return
    act, req_id = cb.data.split(":", 1)
    who = ADMIN_NAMES.get(cb.from_user.id, cb.from_user.full_name)
    text = f"✅ Qabul qildi: <b>{html.escape(who)}</b>" if act == "req_ok" else f"❌ Rad etdi: <b>{html.escape(who)}</b>"
    await sync_admin_cards(bot, req_id, text)
    await cb.answer()


@admins_router.callback_query(AdminFilter(), F.data.startswith("ad_ok:") | F.data.startswith("ad_no:"))
async def on_ad_action(cb: CallbackQuery, bot: Bot) -> None:
    if not cb.data or not cb.from_user:
        await cb.answer()
        return
    act, req_id = cb.data.split(":", 1)
    who = ADMIN_NAMES.get(cb.from_user.id, cb.from_user.full_name)
    ad = PENDING_ADS.pop(req_id, None)
    if not ad:
        await cb.answer("Ko'rib chiqilgan.", show_alert=True)
        return
    if act == "ad_ok":
        add_market_ad(ad["category"], ad["title"], ad["price"], ad["phone"], ad.get("photo_id"))
        try:
            await post_ad_channel(bot, ad)
            text = f"✅ Tasdiqladi va kanalga chiqardi: <b>{html.escape(who)}</b>"
        except Exception as exc:
            logging.error("Kanalga e'lon xatosi: %s", exc)
            text = f"✅ Bazaga qo'shildi ({html.escape(who)}), kanalda xato!"
    else:
        text = f"❌ Rad etdi: <b>{html.escape(who)}</b>"
    await sync_admin_cards(bot, req_id, text)
    await cb.answer()


# ==================== RENDER HTTP SERVER ====================
async def handle_root(request: web.Request) -> web.StreamResponse:
    index_file = Path(__file__).parent / "index.html"
    if index_file.exists():
        return web.FileResponse(index_file)
    return web.Response(text="FAQATDACHA OK")


async def start_http() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", handle_root)
    app.router.add_get("/health", lambda r: web.Response(text="OK"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "10000"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    logging.info("HTTP port %s ochildi", port)
    return runner


# ==================== MAIN ====================
async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable o'rnatilmagan!")
    init_db()
    runner = await start_http()

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.message.middleware(SubMiddleware())
    dp.callback_query.middleware(SubMiddleware())
    dp.include_router(admins_router)
    dp.include_router(users_router)

    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Mini App", web_app=WebAppInfo(url=MINI_APP_URL))
        )
    except Exception as exc:
        logging.warning("Menu button xatosi: %s", exc)

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
