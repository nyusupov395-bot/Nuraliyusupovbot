import asyncio
import os
import sqlite3
from datetime import date, datetime, timedelta

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])

# ---- Sozlamalar (o'zgartirsangiz bo'ladi) ----
NAME = "Nurali"
ADDRESS = "Qo'qon, Doctor Haus yonida"
PHONE = "+998959055155"
OPEN_H, CLOSE_H, STEP_MIN = 10, 22, 30
DAYS_AHEAD = 7
# (xizmat nomi, davomiyligi daqiqada) - davomiylikni o'zingizga moslang
SERVICES = [("Soch olish", 60), ("Soqol shaklini to'g'rilash", 30),
            ("Soch + soqol", 90), ("Bolalar sochi", 30)]
FAQ = [
    ("Navbatni qanday bekor qilaman?",
     "«🗂 Mening yozuvlarim» bo'limiga kirib, navbat yonidagi «Bekor qilish» tugmasini bosing."),
    ("Kechikib qolsam nima bo'ladi?",
     "Iltimos, kechikishingizni oldindan telefon orqali ayting, vaqtni moslashtiramiz."),
    ("Manzil qayerda?", f"{ADDRESS}."),
]

BTN_BOOK = "✂️ Navbat olish"
BTN_MINE = "🗂 Mening yozuvlarim"
BTN_SERV = "📋 Xizmatlar"
BTN_ADDR = "📍 Manzil va ish vaqti"
BTN_FAQ = "❓ Savollar"
BTN_CALL = "📞 Aloqa"
MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=BTN_BOOK)],
              [KeyboardButton(text=BTN_MINE), KeyboardButton(text=BTN_SERV)],
              [KeyboardButton(text=BTN_ADDR), KeyboardButton(text=BTN_FAQ)],
              [KeyboardButton(text=BTN_CALL)]],
    resize_keyboard=True)

# ---- Baza ----
con = sqlite3.connect("navbat.db", check_same_thread=False)
con.execute("""CREATE TABLE IF NOT EXISTS bookings(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    phone TEXT, service TEXT, dur INTEGER, day TEXT, time TEXT, status TEXT)""")
con.execute("CREATE TABLE IF NOT EXISTS rest(day TEXT PRIMARY KEY)")
con.commit()


def fmt_dur(m):
    h, mi = divmod(m, 60)
    return " ".join(x for x in (f"{h} soat" if h else "", f"{mi} daqiqa" if mi else "") if x)


def fmt_day(day):
    return datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m")


def to_min(t):
    h, mi = t.split(":")
    return int(h) * 60 + int(mi)


def is_rest(day):
    return con.execute("SELECT 1 FROM rest WHERE day=?", (day,)).fetchone() is not None


def busy_slots(day):
    s = set()
    rows = con.execute("SELECT time,dur FROM bookings WHERE day=? "
                       "AND status IN ('pending','confirmed')", (day,)).fetchall()
    for t, dur in rows:
        a = to_min(t)
        s.update(range(a, a + dur, STEP_MIN))
    return s


def free_times(day, dur):
    busy, out, now = busy_slots(day), [], datetime.now()
    base = datetime.strptime(day, "%Y-%m-%d")
    m = OPEN_H * 60
    while m + dur <= CLOSE_H * 60:
        if all(x not in busy for x in range(m, m + dur, STEP_MIN)) and base + timedelta(minutes=m) > now:
            out.append(f"{m // 60:02d}:{m % 60:02d}")
        m += STEP_MIN
    return out


def grid(buttons, n):
    return [buttons[i:i + n] for i in range(0, len(buttons), n)]


class Form(StatesGroup):
    name = State()
    phone = State()


r = Router()


@r.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(f"Assalomu alaykum! ✂️ {NAME} sartaroshxonasiga xush kelibsiz.\n"
                   "Navbat olish uchun pastdagi tugmani bosing.", reply_markup=MENU)


@r.message(F.text == BTN_SERV)
async def services(m: Message):
    await m.answer("Xizmatlarimiz:\n" + "\n".join(f"• {s} — {fmt_dur(d)}" for s, d in SERVICES))


@r.message(F.text == BTN_ADDR)
async def addr(m: Message):
    await m.answer(f"📍 Manzil: {ADDRESS}\n🕙 Ish vaqti: {OPEN_H:02d}:00–{CLOSE_H:02d}:00")


@r.message(F.text == BTN_CALL)
async def call(m: Message):
    await m.answer(f"📞 Telefon: {PHONE}\nTelegram: @nuraliyusup0v")


# ---- Savollar ----
@r.message(F.text == BTN_FAQ)
async def faq(m: Message):
    kb = [[InlineKeyboardButton(text=q, callback_data=f"faq:{i}")] for i, (q, _) in enumerate(FAQ)]
    await m.answer("Ko'p beriladigan savollar:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@r.callback_query(F.data.startswith("faq:"))
async def faq_answer(c: CallbackQuery):
    q, a = FAQ[int(c.data.split(":")[1])]
    await c.message.answer(f"{q}\n\n{a}")
    await c.answer()


# ---- Mening yozuvlarim ----
@r.message(F.text == BTN_MINE)
async def mine(m: Message):
    rows = con.execute(
        "SELECT id,service,day,time,status FROM bookings WHERE user_id=? AND day>=? "
        "AND status IN ('pending','confirmed') ORDER BY day,time",
        (m.from_user.id, date.today().isoformat())).fetchall()
    if not rows:
        await m.answer("Sizda hozircha yozuv yo'q.")
        return
    for bid, svc, day, t, st in rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Bekor qilish", callback_data=f"cx:{bid}")]])
        status = "✅ tasdiqlangan" if st == "confirmed" else "⏳ tasdiq kutilmoqda"
        await m.answer(f"{svc}\n{fmt_day(day)}, {t}\n{status}", reply_markup=kb)


@r.callback_query(F.data.startswith("cx:"))
async def cancel(c: CallbackQuery, bot: Bot):
    bid = int(c.data.split(":")[1])
    row = con.execute("SELECT service,day,time,name FROM bookings WHERE id=? AND user_id=? "
                      "AND status IN ('pending','confirmed')", (bid, c.from_user.id)).fetchone()
    if not row:
        await c.answer("Bu yozuv topilmadi.", show_alert=True)
        return
    con.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (bid,))
    con.commit()
    await c.message.edit_text(f"❌ Bekor qilindi: {row[0]}, {fmt_day(row[1])} {row[2]}")
    await bot.send_message(ADMIN_ID, f"Mijoz navbatni bekor qildi: {row[3]}, "
                                     f"{fmt_day(row[1])} {row[2]} ({row[0]})")
    await c.answer()


# ---- Navbat olish ----
@r.message(F.text == BTN_BOOK)
async def book(m: Message, state: FSMContext):
    await state.clear()
    kb = [[InlineKeyboardButton(text=f"{s} · {fmt_dur(d)}", callback_data=f"svc:{i}")]
          for i, (s, d) in enumerate(SERVICES)]
    await m.answer("Qaysi xizmat kerak?", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@r.callback_query(F.data.startswith("svc:"))
async def pick_service(c: CallbackQuery, state: FSMContext):
    s, d = SERVICES[int(c.data.split(":")[1])]
    await state.update_data(service=s, dur=d)
    btns, today = [], date.today()
    for k in range(DAYS_AHEAD):
        day = (today + timedelta(days=k)).isoformat()
        if not is_rest(day):
            btns.append(InlineKeyboardButton(text=fmt_day(day), callback_data=f"day:{day}"))
    await c.message.edit_text(f"{s}. Qaysi kuni?",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=grid(btns, 4)))
    await c.answer()


@r.callback_query(F.data.startswith("day:"))
async def pick_day(c: CallbackQuery, state: FSMContext):
    day = c.data.split(":", 1)[1]
    data = await state.get_data()
    times = free_times(day, data["dur"])
    if not times:
        await c.answer("Bu kunda bo'sh vaqt yo'q. Boshqa kunni tanlang.", show_alert=True)
        return
    await state.update_data(day=day)
    btns = [InlineKeyboardButton(text=t, callback_data=f"tm:{t}") for t in times]
    await c.message.edit_text(f"{fmt_day(day)} uchun bo'sh vaqtlar:",
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=grid(btns, 4)))
    await c.answer()


@r.callback_query(F.data.startswith("tm:"))
async def pick_time(c: CallbackQuery, state: FSMContext):
    t = c.data.split(":", 1)[1]
    data = await state.get_data()
    if t not in free_times(data["day"], data["dur"]):
        await c.answer("Bu vaqt band bo'lib qoldi. Boshqasini tanlang.", show_alert=True)
        return
    await state.update_data(time=t)
    await state.set_state(Form.name)
    await c.message.edit_text(f"{fmt_day(data['day'])}, {t}. Yaxshi!")
    await c.message.answer("Ismingizni yozing:")
    await c.answer()


@r.message(Form.name)
async def get_name(m: Message, state: FSMContext):
    await state.update_data(name=(m.text or "").strip()[:60])
    await state.set_state(Form.phone)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Raqamimni yuborish", request_contact=True)]],
        resize_keyboard=True, one_time_keyboard=True)
    await m.answer("Telefon raqamingizni yuboring (tugma yoki yozib):", reply_markup=kb)


@r.message(Form.phone)
async def get_phone(m: Message, state: FSMContext, bot: Bot):
    phone = m.contact.phone_number if m.contact else (m.text or "").strip()
    d = await state.get_data()
    await state.clear()
    if d["time"] not in free_times(d["day"], d["dur"]):
        await m.answer("Kechirasiz, bu vaqt hozirgina band bo'ldi. Qaytadan urinib ko'ring.",
                       reply_markup=MENU)
        return
    cur = con.execute(
        "INSERT INTO bookings(user_id,name,phone,service,dur,day,time,status) "
        "VALUES(?,?,?,?,?,?,?,'pending')",
        (m.from_user.id, d["name"], phone, d["service"], d["dur"], d["day"], d["time"]))
    con.commit()
    bid = cur.lastrowid
    await m.answer("✅ So'rovingiz yuborildi. Usta tasdiqlagach xabar keladi.", reply_markup=MENU)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"ok:{bid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"no:{bid}")]])
    await bot.send_message(
        ADMIN_ID,
        f"Yangi navbat #{bid}\n{d['service']} ({fmt_dur(d['dur'])})\n"
        f"{fmt_day(d['day'])}, {d['time']}\n{d['name']}, {phone}", reply_markup=kb)


# ---- Usta: tasdiqlash / rad etish ----
@r.callback_query(F.data.regexp(r"^(ok|no):\d+$"), F.from_user.id == ADMIN_ID)
async def decide(c: CallbackQuery, bot: Bot):
    act, bid = c.data.split(":")
    row = con.execute("SELECT user_id,day,time FROM bookings WHERE id=?", (bid,)).fetchone()
    if not row:
        await c.answer("Topilmadi")
        return
    uid, day, t = row
    if act == "ok":
        con.execute("UPDATE bookings SET status='confirmed' WHERE id=?", (bid,))
        await bot.send_message(uid, f"✅ Navbatingiz tasdiqlandi: {fmt_day(day)}, {t}.\n"
                                    f"Manzil: {ADDRESS}")
        label = "✅ Tasdiqlandi"
    else:
        con.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (bid,))
        await bot.send_message(uid, f"Kechirasiz, {fmt_day(day)} {t} vaqti to'g'ri kelmadi. "
                                    f"Iltimos, boshqa vaqtni tanlang.")
        label = "❌ Rad etildi"
    con.commit()
    await c.message.edit_text(c.message.text + f"\n\n{label}")
    await c.answer()


# ---- Usta buyruqlari ----
@r.message(Command("bugun"), F.from_user.id == ADMIN_ID)
async def today_list(m: Message):
    rows = con.execute("SELECT time,name,phone,service FROM bookings WHERE day=? AND status='confirmed' "
                       "ORDER BY time", (date.today().isoformat(),)).fetchall()
    await m.answer("\n".join(f"{t} - {n}, {p} ({s})" for t, n, p, s in rows) or "Bugun navbat yo'q.")


@r.message(Command("dam"), F.from_user.id == ADMIN_ID)
async def toggle_rest(m: Message):
    parts = (m.text or "").split()
    if len(parts) != 2:
        await m.answer("Yozing: /dam 2026-12-15")
        return
    day = parts[1]
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        await m.answer("Sana noto'g'ri. Misol: /dam 2026-12-15")
        return
    if is_rest(day):
        con.execute("DELETE FROM rest WHERE day=?", (day,))
        await m.answer(f"{fmt_day(day)} endi ish kuni.")
    else:
        con.execute("INSERT INTO rest(day) VALUES(?)", (day,))
        await m.answer(f"{fmt_day(day)} dam olish kuni qilindi.")
    con.commit()


async def main():
    bot = Bot(TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(r)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
