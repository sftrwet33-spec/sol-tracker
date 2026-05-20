import os
import json
import logging
import asyncio
import aiohttp
from datetime import datetime
from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)
from telegram.constants import ParseMode

load_dotenv()

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN     = os.getenv("BOT_TOKEN")
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY")
WEBHOOK_URL   = os.getenv("WEBHOOK_URL")          # https://yourdomain.com/webhook
DB_FILE       = "wallets.json"

HELIUS_BASE   = "https://api.helius.xyz/v0"

# ── Conversation states ────────────────────────────────────────────────────────
WAIT_ADDRESS, WAIT_LABEL, WAIT_DEL_CONFIRM = range(3)

# ══════════════════════════════════════════════════════════════════════════════
# DB helpers (simple JSON)
# ══════════════════════════════════════════════════════════════════════════════

def load_db() -> dict:
    if os.path.exists(DB_FILE):
        with open(DB_FILE) as f:
            return json.load(f)
    return {"wallets": {}, "settings": {"alerts_enabled": True, "min_amount": 0}}

def save_db(db: dict):
    with open(DB_FILE, "w") as f:
        json.dump(db, f, indent=2, ensure_ascii=False)

def get_wallets() -> dict:
    return load_db()["wallets"]

def get_settings() -> dict:
    return load_db()["settings"]

# ══════════════════════════════════════════════════════════════════════════════
# Helius API
# ══════════════════════════════════════════════════════════════════════════════

async def helius_register_webhook(addresses: list[str]) -> bool:
    """Register / update a single webhook covering all tracked addresses."""
    if not addresses:
        return True
    url = f"{HELIUS_BASE}/webhooks?api-key={HELIUS_API_KEY}"
    payload = {
        "webhookURL": f"{WEBHOOK_URL}/helius",
        "transactionTypes": ["Any"],
        "accountAddresses": addresses,
        "webhookType": "enhanced",
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=payload) as r:
            ok = r.status in (200, 201)
            if not ok:
                logger.error("Helius register failed: %s %s", r.status, await r.text())
            return ok

async def helius_delete_webhook(webhook_id: str) -> bool:
    url = f"{HELIUS_BASE}/webhooks/{webhook_id}?api-key={HELIUS_API_KEY}"
    async with aiohttp.ClientSession() as s:
        async with s.delete(url) as r:
            return r.status == 200

async def helius_list_webhooks() -> list:
    url = f"{HELIUS_BASE}/webhooks?api-key={HELIUS_API_KEY}"
    async with aiohttp.ClientSession() as s:
        async with s.get(url) as r:
            if r.status == 200:
                return await r.json()
    return []

async def refresh_helius_webhook():
    """Delete all existing webhooks and create one with current address list."""
    hooks = await helius_list_webhooks()
    for h in hooks:
        await helius_delete_webhook(h["webhookID"])

    wallets = get_wallets()
    addresses = [w["address"] for w in wallets.values()]
    if addresses:
        await helius_register_webhook(addresses)

# ══════════════════════════════════════════════════════════════════════════════
# UI builders
# ══════════════════════════════════════════════════════════════════════════════

def main_menu_keyboard() -> InlineKeyboardMarkup:
    db = load_db()
    wallet_count = len(db["wallets"])
    alerts_icon  = "🔔" if db["settings"]["alerts_enabled"] else "🔕"

    kb = [
        [
            InlineKeyboardButton("👛  Мои кошельки", callback_data="list_wallets"),
            InlineKeyboardButton(f"➕  Добавить", callback_data="add_wallet"),
        ],
        [
            InlineKeyboardButton("📊  Статистика",   callback_data="stats"),
            InlineKeyboardButton(f"{alerts_icon}  Алерты",    callback_data="toggle_alerts"),
        ],
        [
            InlineKeyboardButton("⚙️  Настройки",   callback_data="settings"),
            InlineKeyboardButton("ℹ️  Помощь",       callback_data="help"),
        ],
    ]
    return InlineKeyboardMarkup(kb)


def wallet_list_keyboard(wallets: dict) -> InlineKeyboardMarkup:
    kb = []
    for key, w in wallets.items():
        label    = w.get("label", key[:8])
        status   = "🟢" if w.get("active", True) else "🔴"
        kb.append([
            InlineKeyboardButton(f"{status} {label}", callback_data=f"wallet_detail:{key}"),
        ])
    kb.append([InlineKeyboardButton("➕ Добавить кошелёк", callback_data="add_wallet")])
    kb.append([InlineKeyboardButton("🏠 Главное меню",      callback_data="main_menu")])
    return InlineKeyboardMarkup(kb)


def wallet_detail_keyboard(key: str, wallet: dict) -> InlineKeyboardMarkup:
    active      = wallet.get("active", True)
    toggle_text = "🔕 Выключить алерты" if active else "🔔 Включить алерты"
    kb = [
        [InlineKeyboardButton(toggle_text, callback_data=f"toggle_wallet:{key}")],
        [
            InlineKeyboardButton("✏️ Переименовать", callback_data=f"rename_wallet:{key}"),
            InlineKeyboardButton("🗑 Удалить",        callback_data=f"del_wallet:{key}"),
        ],
        [InlineKeyboardButton("⬅️ Назад к списку",   callback_data="list_wallets")],
    ]
    return InlineKeyboardMarkup(kb)


def settings_keyboard(settings: dict) -> InlineKeyboardMarkup:
    min_a = settings.get("min_amount", 0)
    kb = [
        [InlineKeyboardButton(f"💰 Мин. сумма: {min_a} SOL", callback_data="set_min_amount")],
        [InlineKeyboardButton("🔄 Обновить вебхуки Helius",   callback_data="refresh_webhooks")],
        [InlineKeyboardButton("🏠 Главное меню",              callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(kb)


# ══════════════════════════════════════════════════════════════════════════════
# Message formatters
# ══════════════════════════════════════════════════════════════════════════════

BANNER = """
╔══════════════════════════════╗
║   🔭  SOL WALLET TRACKER     ║
╚══════════════════════════════╝"""

def fmt_main(db: dict) -> str:
    wcount  = len(db["wallets"])
    active  = sum(1 for w in db["wallets"].values() if w.get("active", True))
    alerts  = "✅ включены" if db["settings"]["alerts_enabled"] else "❌ выключены"
    return (
        f"{BANNER}\n\n"
        f"👛  Кошельков: <b>{wcount}</b>  |  🟢 Активных: <b>{active}</b>\n"
        f"🔔  Алерты: {alerts}\n\n"
        f"Выбери действие 👇"
    )

def fmt_wallet(key: str, w: dict) -> str:
    addr   = w["address"]
    label  = w.get("label", "—")
    added  = w.get("added", "—")
    active = "🟢 Активен" if w.get("active", True) else "🔴 Выключен"
    txcount = w.get("tx_count", 0)
    return (
        f"<b>👛 {label}</b>\n\n"
        f"📍 Адрес:\n<code>{addr}</code>\n\n"
        f"📅 Добавлен: <b>{added}</b>\n"
        f"📊 Транзакций поймано: <b>{txcount}</b>\n"
        f"⚡ Статус: {active}"
    )

def fmt_stats(db: dict) -> str:
    wallets  = db["wallets"]
    total_tx = sum(w.get("tx_count", 0) for w in wallets.values())
    active   = sum(1 for w in wallets.values() if w.get("active", True))
    lines    = ["<b>📊 Статистика трекера</b>\n"]
    lines.append(f"👛 Кошельков: <b>{len(wallets)}</b>")
    lines.append(f"🟢 Активных: <b>{active}</b>")
    lines.append(f"⚡ Всего транзакций: <b>{total_tx}</b>\n")
    if wallets:
        lines.append("─────────────────────")
        for w in wallets.values():
            lbl = w.get("label", w["address"][:8])
            tc  = w.get("tx_count", 0)
            st  = "🟢" if w.get("active", True) else "🔴"
            lines.append(f"{st} <b>{lbl}</b>: {tc} tx")
    return "\n".join(lines)

# ══════════════════════════════════════════════════════════════════════════════
# Handlers — main flow
# ══════════════════════════════════════════════════════════════════════════════

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    db = load_db()
    await update.message.reply_text(
        fmt_main(db),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )

async def cmd_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    db = load_db()
    await update.message.reply_text(
        fmt_main(db),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(),
    )

# ── Callback router ────────────────────────────────────────────────────────────

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q    = update.callback_query
    data = q.data
    await q.answer()

    # ── main menu ──
    if data == "main_menu":
        db = load_db()
        await q.edit_message_text(
            fmt_main(db), parse_mode=ParseMode.HTML,
            reply_markup=main_menu_keyboard()
        )

    # ── wallet list ──
    elif data == "list_wallets":
        wallets = get_wallets()
        if not wallets:
            text = "👛 <b>Список пустой</b>\n\nДобавь первый кошелёк 👇"
        else:
            text = f"👛 <b>Отслеживаемые кошельки</b> ({len(wallets)})\n\nНажми на кошелёк для управления:"
        await q.edit_message_text(
            text, parse_mode=ParseMode.HTML,
            reply_markup=wallet_list_keyboard(wallets)
        )

    # ── wallet detail ──
    elif data.startswith("wallet_detail:"):
        key     = data.split(":", 1)[1]
        wallets = get_wallets()
        w       = wallets.get(key)
        if not w:
            await q.answer("Кошелёк не найден", show_alert=True)
            return
        await q.edit_message_text(
            fmt_wallet(key, w), parse_mode=ParseMode.HTML,
            reply_markup=wallet_detail_keyboard(key, w)
        )

    # ── toggle single wallet ──
    elif data.startswith("toggle_wallet:"):
        key = data.split(":", 1)[1]
        db  = load_db()
        if key in db["wallets"]:
            db["wallets"][key]["active"] = not db["wallets"][key].get("active", True)
            save_db(db)
            w = db["wallets"][key]
            await q.edit_message_text(
                fmt_wallet(key, w), parse_mode=ParseMode.HTML,
                reply_markup=wallet_detail_keyboard(key, w)
            )

    # ── delete wallet ──
    elif data.startswith("del_wallet:"):
        key = data.split(":", 1)[1]
        db  = load_db()
        w   = db["wallets"].get(key)
        if w:
            label = w.get("label", key[:8])
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Да, удалить",  callback_data=f"confirm_del:{key}"),
                InlineKeyboardButton("❌ Отмена",       callback_data=f"wallet_detail:{key}"),
            ]])
            await q.edit_message_text(
                f"🗑 Удалить кошелёк <b>{label}</b>?\n\n"
                f"<code>{w['address']}</code>",
                parse_mode=ParseMode.HTML, reply_markup=kb
            )

    elif data.startswith("confirm_del:"):
        key = data.split(":", 1)[1]
        db  = load_db()
        w   = db["wallets"].pop(key, None)
        if w:
            save_db(db)
            asyncio.create_task(refresh_helius_webhook())
            label = w.get("label", key[:8])
            await q.answer(f"✅ {label} удалён", show_alert=False)
        wallets = get_wallets()
        await q.edit_message_text(
            f"👛 <b>Отслеживаемые кошельки</b> ({len(wallets)})",
            parse_mode=ParseMode.HTML,
            reply_markup=wallet_list_keyboard(wallets)
        )

    # ── rename wallet ──
    elif data.startswith("rename_wallet:"):
        key = data.split(":", 1)[1]
        ctx.user_data["rename_key"] = key
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("❌ Отмена", callback_data=f"wallet_detail:{key}")
        ]])
        await q.edit_message_text(
            "✏️ Введи новое название кошелька:",
            reply_markup=kb
        )
        return WAIT_LABEL

    # ── toggle global alerts ──
    elif data == "toggle_alerts":
        db = load_db()
        db["settings"]["alerts_enabled"] = not db["settings"].get("alerts_enabled", True)
        save_db(db)
        await q.edit_message_text(
            fmt_main(db), parse_mode=ParseMode.HTML,
            reply_markup=main_menu_keyboard()
        )

    # ── stats ──
    elif data == "stats":
        db = load_db()
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 Обновить", callback_data="stats"),
            InlineKeyboardButton("🏠 Меню",     callback_data="main_menu"),
        ]])
        await q.edit_message_text(
            fmt_stats(db), parse_mode=ParseMode.HTML, reply_markup=kb
        )

    # ── settings ──
    elif data == "settings":
        settings = get_settings()
        await q.edit_message_text(
            "⚙️ <b>Настройки</b>", parse_mode=ParseMode.HTML,
            reply_markup=settings_keyboard(settings)
        )

    # ── refresh webhooks ──
    elif data == "refresh_webhooks":
        await q.answer("⏳ Обновляю вебхуки...", show_alert=False)
        await refresh_helius_webhook()
        await q.answer("✅ Вебхуки обновлены!", show_alert=True)

    # ── help ──
    elif data == "help":
        text = (
            "ℹ️ <b>Как пользоваться</b>\n\n"
            "1️⃣ <b>Добавить кошелёк</b> — нажми ➕ и отправь Solana-адрес\n"
            "2️⃣ <b>Алерты</b> — приходят при каждой транзакции\n"
            "3️⃣ <b>Вкл/Выкл</b> — можно отключить алерты для конкретного кошелька\n"
            "4️⃣ <b>Статистика</b> — сколько tx поймано по каждому кошельку\n\n"
            "🔧 <b>Команды:</b>\n"
            "/start — главное меню\n"
            "/add &lt;адрес&gt; — быстро добавить кошелёк\n"
            "/list — список кошельков\n"
            "/stats — статистика\n"
        )
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("🏠 Главное меню", callback_data="main_menu")
        ]])
        await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)

    # ── add wallet (button) ──
    elif data == "add_wallet":
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("❌ Отмена", callback_data="main_menu")
        ]])
        await q.edit_message_text(
            "➕ <b>Добавить кошелёк</b>\n\n"
            "Отправь Solana-адрес (базе58, ~44 символа):",
            parse_mode=ParseMode.HTML, reply_markup=kb
        )
        ctx.user_data["awaiting"] = "address"

# ── Text input handler ─────────────────────────────────────────────────────────

async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text     = update.message.text.strip()
    awaiting = ctx.user_data.get("awaiting")

    # ── got address ──
    if awaiting == "address":
        if len(text) < 32 or len(text) > 48:
            await update.message.reply_text(
                "❌ Похоже это не Solana-адрес. Попробуй ещё раз или /start."
            )
            return
        ctx.user_data["pending_address"] = text
        ctx.user_data["awaiting"]        = "label"
        await update.message.reply_text(
            f"✅ Адрес принят!\n<code>{text}</code>\n\n"
            "Дай название этому кошельку (напр. <i>Dev wallet 1</i>):",
            parse_mode=ParseMode.HTML
        )
        return

    # ── got label ──
    if awaiting == "label":
        address = ctx.user_data.pop("pending_address", None)
        label   = text
        ctx.user_data["awaiting"] = None

        if not address:
            await update.message.reply_text("⚠️ Что-то пошло не так. Начни заново: /start")
            return

        db  = load_db()
        key = address[:16]
        db["wallets"][key] = {
            "address": address,
            "label":   label,
            "active":  True,
            "added":   datetime.now().strftime("%d.%m.%Y %H:%M"),
            "tx_count": 0,
        }
        save_db(db)
        asyncio.create_task(refresh_helius_webhook())

        await update.message.reply_text(
            f"🎉 <b>Кошелёк добавлен!</b>\n\n"
            f"🏷 Label: <b>{label}</b>\n"
            f"📍 Адрес: <code>{address}</code>\n\n"
            f"Алерты уже работают 🔔",
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu_keyboard()
        )
        return

    # ── rename ──
    rename_key = ctx.user_data.pop("rename_key", None)
    if rename_key:
        db = load_db()
        if rename_key in db["wallets"]:
            db["wallets"][rename_key]["label"] = text
            save_db(db)
            await update.message.reply_text(
                f"✅ Кошелёк переименован в <b>{text}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=main_menu_keyboard()
            )
        return

    # default
    await update.message.reply_text(
        "Используй кнопки или /start 🙂",
        reply_markup=main_menu_keyboard()
    )

# ── Quick commands ─────────────────────────────────────────────────────────────

async def cmd_add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Использование: /add <solana_address>")
        return
    address = args[0].strip()
    if len(address) < 32:
        await update.message.reply_text("❌ Адрес слишком короткий")
        return
    ctx.user_data["pending_address"] = address
    ctx.user_data["awaiting"]        = "label"
    await update.message.reply_text(
        f"📍 Адрес: <code>{address}</code>\n\nДай название:",
        parse_mode=ParseMode.HTML
    )

async def cmd_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    wallets = get_wallets()
    if not wallets:
        await update.message.reply_text("Список пустой. Добавь кошелёк: /add <адрес>")
        return
    await update.message.reply_text(
        f"👛 <b>Кошельки</b> ({len(wallets)})",
        parse_mode=ParseMode.HTML,
        reply_markup=wallet_list_keyboard(wallets)
    )

async def cmd_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    db = load_db()
    await update.message.reply_text(fmt_stats(db), parse_mode=ParseMode.HTML)

# ══════════════════════════════════════════════════════════════════════════════
# Alert sender (called from webhook server)
# ══════════════════════════════════════════════════════════════════════════════

async def send_alert(app: Application, chat_id: int, wallet_key: str, tx: dict):
    db = load_db()
    w  = db["wallets"].get(wallet_key)
    if not w or not w.get("active", True):
        return
    if not db["settings"].get("alerts_enabled", True):
        return

    # bump counter
    db["wallets"][wallet_key]["tx_count"] = w.get("tx_count", 0) + 1
    save_db(db)

    label    = w.get("label", wallet_key[:8])
    sig      = tx.get("signature", "—")[:20] + "..."
    tx_type  = tx.get("type", "Unknown")
    fee_sol  = tx.get("fee", 0) / 1_000_000_000
    timestamp = datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    # token transfers
    transfers = tx.get("tokenTransfers", []) or []
    native    = tx.get("nativeTransfers", []) or []

    lines = [
        f"⚡ <b>НОВАЯ ТРАНЗАКЦИЯ</b>",
        f"",
        f"🏷  <b>{label}</b>",
        f"📍 <code>{w['address'][:20]}...</code>",
        f"🔖 Тип: <b>{tx_type}</b>",
        f"",
    ]

    if native:
        for nt in native[:3]:
            amt = nt.get("amount", 0) / 1_000_000_000
            frm = nt.get("fromUserAccount", "?")[:10]
            to  = nt.get("toUserAccount",   "?")[:10]
            arrow = "📥" if to.lower() in w["address"].lower()[:10] else "📤"
            lines.append(f"{arrow} <b>{amt:.4f} SOL</b>  {frm}→{to}")

    if transfers:
        for t in transfers[:3]:
            amt    = t.get("tokenAmount", 0)
            mint   = t.get("mint", "")[:10]
            lines.append(f"🔄 <b>{amt} {mint}...</b>")

    lines += [
        f"",
        f"💸 Комиссия: <b>{fee_sol:.6f} SOL</b>",
        f"🔗 <a href='https://solscan.io/tx/{tx.get('signature','')}'>Открыть в Solscan</a>",
        f"🕒 {timestamp}",
    ]

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔕 Заглушить кошелёк", callback_data=f"toggle_wallet:{wallet_key}"),
        InlineKeyboardButton("📊 Статистика",         callback_data="stats"),
    ]])

    await app.bot.send_message(
        chat_id=chat_id,
        text="\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=kb,
        disable_web_page_preview=True,
    )

# ══════════════════════════════════════════════════════════════════════════════
# App setup
# ══════════════════════════════════════════════════════════════════════════════

def build_app() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("menu",  cmd_menu))
    app.add_handler(CommandHandler("add",   cmd_add))
    app.add_handler(CommandHandler("list",  cmd_list))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    return app

async def set_commands(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Главное меню"),
        BotCommand("add",   "Добавить кошелёк"),
        BotCommand("list",  "Список кошельков"),
        BotCommand("stats", "Статистика"),
    ])

if __name__ == "__main__":
    application = build_app()
    async def post_init(app):
        await set_commands(app)
    application.post_init = post_init
    application.run_polling(drop_pending_updates=True)
