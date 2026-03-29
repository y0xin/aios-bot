import os
import asyncio
import logging
import json
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
log = logging.getLogger(__name__)

TOKEN = os.environ.get("TELEGRAM_TOKEN", "8757969650:AAE-4MltoLWbMEpHEIdrW_48zXffeG-KdV8")
N8N_URL = os.environ.get("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/telegram")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "AIzaSyBgDgH7K3REtfOCPLjne1vbxmqUhmJBTD8")

# In-memory storage (Redis o'rniga)
_store: dict = {}

AGENTS = {
    "email":    "📧 Email агент",
    "calendar": "📅 Календарь агент",
    "docs":     "📄 Документы агент",
    "tasks":    "✅ Задачи агент",
}

AGENT_PROMPTS = {
    "email":    "Ты Email агент. Помогаешь читать, писать и отправлять письма через Gmail. Отвечай на русском языке.",
    "calendar": "Ты Календарь агент. Помогаешь управлять встречами и событиями в Google Calendar. Отвечай на русском языке.",
    "docs":     "Ты Документы агент. Помогаешь создавать и редактировать документы в Google Docs и Drive. Отвечай на русском языке.",
    "tasks":    "Ты Задачи агент. Помогаешь управлять задачами и проектами в Google Sheets. Отвечай на русском языке.",
}

INTENTS = {
    "email":    ["email", "письмо", "почта", "gmail", "отправить", "прочитать", "входящие", "написать"],
    "calendar": ["встреча", "календарь", "расписание", "событие", "сегодня", "завтра", "напоминание"],
    "docs":     ["документ", "doc", "файл", "создать", "drive", "написать", "текст"],
    "tasks":    ["задача", "task", "таблица", "проект", "список", "sheets"],
}


def get_agent(uid: int) -> str:
    return _store.get(f"agent:{uid}", "email")


def set_agent(uid: int, agent: str):
    _store[f"agent:{uid}"] = agent


def save_log(uid: int, agent: str, msg: str, resp: str):
    key = f"logs:{uid}"
    entry = json.dumps({"ts": datetime.utcnow().strftime("%d.%m %H:%M"), "agent": agent, "msg": msg[:150], "resp": resp[:150]})
    _store.setdefault(key, [])
    _store[key].insert(0, entry)
    _store[key] = _store[key][:50]


def detect_agent(current: str, text: str) -> str:
    lower = text.lower()
    for agent, keywords in INTENTS.items():
        if any(k in lower for k in keywords):
            return agent
    return current


def agent_keyboard():
    buttons = [[InlineKeyboardButton(name, callback_data=f"agent:{key}")] for key, name in AGENTS.items()]
    buttons.append([InlineKeyboardButton("📋 История запросов", callback_data="logs")])
    return InlineKeyboardMarkup(buttons)


async def call_gemini(agent: str, text: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_KEY}"
    prompt = f"{AGENT_PROMPTS[agent]}\n\nЗапрос пользователя: {text}"
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, json=body)
            data = r.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        log.error(f"Gemini error: {e}")
        return f"❌ Ошибка Gemini: {e}"


async def call_n8n_or_gemini(uid: int, agent: str, text: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(N8N_URL, json={"user_id": uid, "agent": agent, "message": text})
            if r.status_code == 200:
                data = r.json()
                return data.get("response") or data.get("text") or str(data)
    except:
        pass
    return await call_gemini(agent, text)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    name = update.effective_user.first_name or "пользователь"
    agent = get_agent(uid)
    await update.message.reply_text(
        f"🤖 *AI-OS — Telegram Gateway*\n\n"
        f"Привет, {name}!\n\n"
        f"Активный агент: *{AGENTS[agent]}*\n\n"
        f"Просто напишите сообщение или выберите агента:",
        parse_mode="Markdown",
        reply_markup=agent_keyboard(),
    )


async def cmd_agents(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🤖 Выберите агента:", reply_markup=agent_keyboard())


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 *Справка AI-OS*\n\n"
        "📧 *Email агент* — читать/писать письма\n"
        "   Пример: _покажи новые письма_\n\n"
        "📅 *Календарь агент* — встречи и события\n"
        "   Пример: _что у меня сегодня?_\n\n"
        "📄 *Документы агент* — Google Docs/Drive\n"
        "   Пример: _создай документ с планом_\n\n"
        "✅ *Задачи агент* — Google Sheets\n"
        "   Пример: _добавь задачу: купить хлеб_\n\n"
        "*/start* — главное меню\n"
        "*/agents* — выбор агента\n"
        "*/logs* — история запросов",
        parse_mode="Markdown",
    )


async def cmd_logs(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    entries = _store.get(f"logs:{uid}", [])[:10]
    if not entries:
        await update.message.reply_text("📋 История пуста.")
        return
    text = "📋 *Последние запросы:*\n\n"
    for e in entries:
        d = json.loads(e)
        text += f"🕐 `{d['ts']}` | *{d['agent']}*\n💬 {d['msg']}\n\n"
    await update.message.reply_text(text, parse_mode="Markdown")


async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id

    if q.data.startswith("agent:"):
        agent = q.data.split(":")[1]
        set_agent(uid, agent)
        await q.edit_message_text(
            f"✅ Активирован *{AGENTS[agent]}*\n\nНапишите ваш запрос:",
            parse_mode="Markdown",
            reply_markup=agent_keyboard(),
        )
    elif q.data == "logs":
        uid2 = q.from_user.id
        entries = _store.get(f"logs:{uid2}", [])[:10]
        if not entries:
            await q.message.reply_text("📋 История пуста.")
            return
        text = "📋 *Последние запросы:*\n\n"
        for e in entries:
            d = json.loads(e)
            text += f"🕐 `{d['ts']}` | *{d['agent']}*\n💬 {d['msg']}\n\n"
        await q.message.reply_text(text, parse_mode="Markdown")


async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text

    agent = detect_agent(get_agent(uid), text)
    set_agent(uid, agent)

    await update.message.chat.send_action("typing")
    response = await call_n8n_or_gemini(uid, agent, text)
    save_log(uid, agent, text, response)

    await update.message.reply_text(
        f"*{AGENTS[agent]}*\n\n{response}",
        parse_mode="Markdown",
        reply_markup=agent_keyboard(),
    )


async def autonomous_reader(app: Application):
    """Каждые 5 минут проверяет почту/календарь для активных пользователей"""
    await asyncio.sleep(60)
    while True:
        try:
            users = [k.split(":")[1] for k in _store if k.startswith("agent:")]
            for uid_str in users:
                uid = int(uid_str)
                agent = get_agent(uid)
                if agent == "email":
                    result = await call_gemini("email", "Проверь новые письма и дай краткую сводку")
                elif agent == "calendar":
                    result = await call_gemini("calendar", "Покажи события на сегодня")
                else:
                    continue

                if result and len(result) > 30:
                    await app.bot.send_message(
                        chat_id=uid,
                        text=f"🔔 *{AGENTS[agent]} — Автопроверка*\n\n{result}",
                        parse_mode="Markdown",
                    )
        except Exception as e:
            log.error(f"Autonomous reader: {e}")
        await asyncio.sleep(300)


async def post_init(app: Application):
    asyncio.create_task(autonomous_reader(app))
    log.info("AI-OS Bot запущен!")


def main():
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("agents", cmd_agents))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("logs", cmd_logs))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    log.info("Бот запускается...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
