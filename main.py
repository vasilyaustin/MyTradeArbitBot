import asyncio
import aiohttp
import logging
import os
from datetime import datetime

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.environ.get("ARB_BOT_TOKEN", "")
CHAT_ID = None

FEE = 0.999  # 0.1% комиссия за сделку

TRIANGLES = {
    "USDT": [
        ("BTCUSDT", "ETHBTC", "ETHUSDT"),
        ("BTCUSDT", "BNBBTC", "BNBUSDT"),
        ("ETHUSDT", "BNBETH", "BNBUSDT"),
        ("BTCUSDT", "XRPBTC", "XRPUSDT"),
        ("ETHUSDT", "XRPETH", "XRPUSDT"),
        ("BTCUSDT", "ADABTC", "ADAUSDT"),
        ("ETHUSDT", "ADAETH", "ADAUSDT"),
        ("BTCUSDT", "SOLUSDT", "SOLBTC"),
        ("BTCUSDT", "DOTBTC", "DOTUSDT"),
        ("BTCUSDT", "LINKBTC", "LINKUSDT"),
        ("ETHUSDT", "LINKETH", "LINKUSDT"),
        ("BTCUSDT", "LTCBTC", "LTCUSDT"),
        ("BTCUSDT", "AVAXBTC", "AVAXUSDT"),
        ("ETHUSDT", "AVAXETH", "AVAXUSDT"),
        ("BTCUSDT", "ATOMBTC", "ATOMUSDT"),
        ("BTCUSDT", "NEARBTC", "NEARUSDT"),
        ("BTCUSDT", "MATICBTC", "MATICUSDT"),
        ("BTCUSDT", "DOGEBTC", "DOGEUSDT"),
        ("BTCUSDT", "TRXBTC", "TRXUSDT"),
    ],
    "BTC": [
        ("ETHBTC", "BNBETH", "BNBBTC"),
        ("ETHBTC", "ADAETH", "ADABTC"),
        ("ETHBTC", "LINKETH", "LINKBTC"),
        ("ETHBTC", "XRPETH", "XRPBTC"),
    ],
    "ETH": [
        ("BNBETH", "BNBBTC", "ETHBTC"),
        ("ADAETH", "ADABTC", "ETHBTC"),
        ("LINKETH", "LINKBTC", "ETHBTC"),
    ],
}

# ═══════════════════════════════════════
# СОСТОЯНИЕ СИМУЛЯЦИИ
# ═══════════════════════════════════════
sim = {
    "running": False,
    "base": "USDT",
    "capital": 1000.0,
    "balance": 1000.0,
    "min_margin": 0.3,
    "trades": [],
    "total_profit": 0.0,
    "wins": 0,
    "losses": 0,
    "scan_interval": 30,  # секунд между сканами
}


async def send_message(session, text, chat_id=None):
    cid = chat_id or CHAT_ID
    if not cid:
        return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    try:
        await session.post(url, json={
            "chat_id": cid,
            "text": text,
            "parse_mode": "Markdown"
        })
    except Exception as e:
        logger.error(f"Send error: {e}")


async def get_updates(session, offset=0):
    url = f"https://api.telegram.org/bot{TOKEN}/getUpdates"
    try:
        async with session.get(url, params={"offset": offset, "timeout": 30}) as r:
            data = await r.json()
            return data.get("result", [])
    except:
        return []


async def fetch_prices(session):
    url = "https://api.binance.com/api/v3/ticker/bookTicker"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
            data = await r.json()
            prices = {}
            for d in data:
                bid = float(d.get("bidPrice", 0))
                ask = float(d.get("askPrice", 0))
                if bid > 0 and ask > 0:
                    prices[d["symbol"]] = {"bid": bid, "ask": ask}
            return prices
    except Exception as e:
        logger.error(f"Fetch prices error: {e}")
        return {}


def calc_triangle(t, base, capital, prices):
    s1, s2, s3 = t
    p1 = prices.get(s1)
    p2 = prices.get(s2)
    p3 = prices.get(s3)
    if not p1 or not p2 or not p3:
        return None
    try:
        amount = float(capital)

        # Шаг 1
        if s1.endswith(base):
            coin1 = s1[:-len(base)]
            amount = (amount / p1["ask"]) * FEE
        elif s1.startswith(base):
            coin1 = s1[len(base):]
            amount = amount * p1["bid"] * FEE
        else:
            return None

        # Шаг 2
        if s2.startswith(coin1):
            coin2 = s2[len(coin1):]
            amount = (amount / p2["ask"]) * FEE
        elif s2.endswith(coin1):
            coin2 = s2[:-len(coin1)]
            amount = amount * p2["bid"] * FEE
        else:
            return None

        # Шаг 3
        if s3.startswith(coin2):
            amount = amount * p3["bid"] * FEE
        elif s3.endswith(coin2):
            amount = (amount / p3["ask"]) * FEE
        else:
            return None

        profit = amount - capital
        pct = (profit / capital) * 100

        return {
            "chain": f"{s1} → {s2} → {s3}",
            "pct": round(pct, 4),
            "profit": round(profit, 6),
            "end": round(amount, 6),
        }
    except:
        return None


async def run_simulation_scan(session):
    """Один цикл симуляции — сканируем и если есть окно — симулируем сделку"""
    prices = await fetch_prices(session)
    if not prices:
        return None

    tris = TRIANGLES.get(sim["base"], [])
    results = []
    for t in tris:
        r = calc_triangle(t, sim["base"], sim["balance"], prices)
        if r:
            results.append(r)

    if not results:
        return None

    results.sort(key=lambda x: x["pct"], reverse=True)
    best = results[0]

    # Если маржа выше минимума — симулируем сделку
    if best["pct"] >= sim["min_margin"]:
        old_balance = sim["balance"]
        new_balance = sim["balance"] + best["profit"]
        sim["balance"] = new_balance
        sim["total_profit"] += best["profit"]

        trade = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "chain": best["chain"],
            "pct": best["pct"],
            "profit": best["profit"],
            "balance": round(new_balance, 4),
        }
        sim["trades"].append(trade)

        if best["profit"] > 0:
            sim["wins"] += 1
        else:
            sim["losses"] += 1

        return trade, best, results

    return None


def format_trade_alert(trade, best):
    sign = "+" if best["pct"] > 0 else ""
    icon = "🟢" if best["pct"] > 0 else "🔴"
    return (
        f"{icon} *СИМУЛЯЦИЯ СДЕЛКИ*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🔺 Цепочка: `{trade['chain']}`\n"
        f"💰 Маржа: `{sign}{trade['pct']}%`\n"
        f"💵 Прибыль: `{sign}{trade['profit']} {sim['base']}`\n"
        f"📊 Баланс: `{trade['balance']} {sim['base']}`\n"
        f"🕐 {trade['time']}"
    )


def format_stats():
    total = sim["wins"] + sim["losses"]
    winrate = round((sim["wins"] / total * 100), 1) if total > 0 else 0
    roi = round(((sim["balance"] - sim["capital"]) / sim["capital"]) * 100, 2)
    sign = "+" if sim["total_profit"] > 0 else ""
    status = "🟢 Запущена" if sim["running"] else "⏸ Остановлена"

    text = (
        f"📊 *СТАТИСТИКА СИМУЛЯЦИИ*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Статус: {status}\n"
        f"💱 База: *{sim['base']}*\n"
        f"💵 Начальный капитал: *{sim['capital']} {sim['base']}*\n"
        f"💰 Текущий баланс: *{round(sim['balance'], 4)} {sim['base']}*\n"
        f"📈 ROI: *{sign}{roi}%*\n\n"
        f"✅ Прибыльных сделок: *{sim['wins']}*\n"
        f"❌ Убыточных сделок: *{sim['losses']}*\n"
        f"🎯 Winrate: *{winrate}%*\n"
        f"💹 Всего сделок: *{total}*\n"
        f"💵 Общая прибыль: *{sign}{round(sim['total_profit'], 4)} {sim['base']}*\n\n"
        f"⚙️ Мин. маржа: *{sim['min_margin']}%*\n"
        f"⏱ Интервал скана: *{sim['scan_interval']} сек*\n"
    )

    if sim["trades"]:
        text += f"\n📋 *Последние 5 сделок:*\n"
        for t in sim["trades"][-5:][::-1]:
            s = "+" if t["pct"] > 0 else ""
            ico = "🟢" if t["pct"] > 0 else "🔴"
            text += f"{ico} `{t['time']}` {s}{t['pct']}% | баланс: {t['balance']}\n"

    return text


HELP_TEXT = """
🤖 *TRIANGLE ARB BOT — Симуляция*
━━━━━━━━━━━━━━━━━━━━━━

Команды:
/start — запустить бота
/sim\\_start — запустить симуляцию
/sim\\_stop — остановить симуляцию
/sim\\_reset — сбросить статистику
/stats — статистика симуляции
/scan — разовый скан прямо сейчас
/setbase USDT — база (USDT/BTC/ETH)
/setcapital 1000 — капитал
/setmargin 0.3 — мин. маржа %
/setinterval 30 — интервал скана (сек)
/help — помощь

⚠️ Это СИМУЛЯЦИЯ — реальных сделок нет.
Все результаты виртуальные.
"""


async def handle_command(session, text, chat_id):
    global CHAT_ID
    CHAT_ID = chat_id
    parts = text.strip().split()
    cmd = parts[0].lower()

    if cmd == "/start":
        await send_message(session,
            "✅ *Triangle Arb Bot запущен!*\n\n"
            "Режим: *СИМУЛЯЦИЯ* 🧪\n"
            "Реальных сделок нет — только виртуальная торговля.\n\n"
            "Напиши /sim\\_start чтобы начать симуляцию.\n"
            "Напиши /help для списка команд."
        )

    elif cmd == "/sim_start":
        if sim["running"]:
            await send_message(session, "⚠️ Симуляция уже запущена. Смотри /stats")
            return
        sim["running"] = True
        await send_message(session,
            f"🚀 *Симуляция запущена!*\n\n"
            f"💱 База: *{sim['base']}*\n"
            f"💵 Капитал: *{sim['capital']} {sim['base']}*\n"
            f"📈 Мин. маржа: *{sim['min_margin']}%*\n"
            f"⏱ Интервал: *{sim['scan_interval']} сек*\n\n"
            f"Буду присылать сигнал при каждой симулированной сделке.\n"
            f"Остановить: /sim\\_stop"
        )

    elif cmd == "/sim_stop":
        sim["running"] = False
        await send_message(session,
            "⏸ *Симуляция остановлена.*\n\nСмотри результаты: /stats"
        )

    elif cmd == "/sim_reset":
        sim["running"] = False
        sim["balance"] = sim["capital"]
        sim["trades"] = []
        sim["total_profit"] = 0.0
        sim["wins"] = 0
        sim["losses"] = 0
        await send_message(session, "🔄 Симуляция сброшена. Баланс возвращён к начальному.")

    elif cmd == "/stats":
        await send_message(session, format_stats())

    elif cmd == "/scan":
        await send_message(session, "🔍 Сканирую треугольники...")
        prices = await fetch_prices(session)
        if not prices:
            await send_message(session, "❌ Ошибка получения данных.")
            return
        tris = TRIANGLES.get(sim["base"], [])
        results = []
        for t in tris:
            r = calc_triangle(t, sim["base"], sim["capital"], prices)
            if r:
                results.append(r)
        results.sort(key=lambda x: x["pct"], reverse=True)

        text = f"🔺 *СКАН — {sim['base']} | {len(results)} треугольников*\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
        for i, r in enumerate(results[:10], 1):
            s = "+" if r["pct"] > 0 else ""
            ico = "🟢" if r["pct"] > 0 else "🔴"
            text += f"{ico} *{i}.* `{r['chain']}`\n   Маржа: `{s}{r['pct']}%` | Прибыль: {s}{r['profit']} {sim['base']}\n\n"
        text += f"🕐 {datetime.now().strftime('%H:%M:%S')}"
        await send_message(session, text)

    elif cmd == "/setbase":
        if len(parts) < 2:
            await send_message(session, "⚠️ Пример: `/setbase USDT`")
            return
        base = parts[1].upper()
        if base not in TRIANGLES:
            await send_message(session, f"❌ Доступные базы: {', '.join(TRIANGLES.keys())}")
            return
        sim["base"] = base
        sim["balance"] = sim["capital"]
        await send_message(session, f"✅ База изменена на *{base}*. Баланс сброшен.")

    elif cmd == "/setcapital":
        if len(parts) < 2:
            await send_message(session, "⚠️ Пример: `/setcapital 5000`")
            return
        try:
            cap = float(parts[1])
            if cap <= 0:
                raise ValueError
            sim["capital"] = cap
            sim["balance"] = cap
            sim["trades"] = []
            sim["total_profit"] = 0.0
            sim["wins"] = 0
            sim["losses"] = 0
            await send_message(session, f"✅ Капитал изменён на *{cap} {sim['base']}*. Статистика сброшена.")
        except:
            await send_message(session, "❌ Пример: `/setcapital 5000`")

    elif cmd == "/setmargin":
        if len(parts) < 2:
            await send_message(session, "⚠️ Пример: `/setmargin 0.3`")
            return
        try:
            sim["min_margin"] = float(parts[1])
            await send_message(session, f"✅ Мин. маржа изменена на *{sim['min_margin']}%*")
        except:
            await send_message(session, "❌ Пример: `/setmargin 0.3`")

    elif cmd == "/setinterval":
        if len(parts) < 2:
            await send_message(session, "⚠️ Пример: `/setinterval 30`")
            return
        try:
            interval = int(parts[1])
            if interval < 10:
                await send_message(session, "❌ Минимальный интервал 10 секунд")
                return
            sim["scan_interval"] = interval
            await send_message(session, f"✅ Интервал скана изменён на *{interval} сек*")
        except:
            await send_message(session, "❌ Пример: `/setinterval 30`")

    elif cmd == "/help":
        await send_message(session, HELP_TEXT)

    else:
        await send_message(session, "❓ Неизвестная команда. Напиши /help")


async def polling_loop(session):
    offset = 0
    while True:
        updates = await get_updates(session, offset)
        for update in updates:
            offset = update["update_id"] + 1
            msg = update.get("message", {})
            if msg:
                global CHAT_ID
                CHAT_ID = msg["chat"]["id"]
                text = msg.get("text", "")
                if text.startswith("/"):
                    await handle_command(session, text, CHAT_ID)
        await asyncio.sleep(1)


async def simulation_loop(session):
    """Основной цикл симуляции"""
    await asyncio.sleep(10)
    while True:
        if sim["running"] and CHAT_ID:
            try:
                result = await run_simulation_scan(session)
                if result:
                    trade, best, _ = result
                    await send_message(session, format_trade_alert(trade, best))
                    logger.info(f"Sim trade: {trade['chain']} {trade['pct']}% profit={trade['profit']}")
                else:
                    logger.info(f"No opportunity. Balance: {round(sim['balance'], 4)}")
            except Exception as e:
                logger.error(f"Sim loop error: {e}")
        await asyncio.sleep(sim["scan_interval"])


async def main():
    if not TOKEN:
        logger.error("ARB_BOT_TOKEN не установлен!")
        return

    logger.info("Triangle Arb Bot SIMULATION запущен")
    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        await asyncio.gather(
            polling_loop(session),
            simulation_loop(session)
        )


if __name__ == "__main__":
    asyncio.run(main())
