from flask import Flask, request, redirect, jsonify
import psycopg2
import os
import requests
from datetime import datetime

app = Flask(__name__)

# ========== КОНФИГУРАЦИЯ ==========
DATABASE_URL = os.environ.get("DATABASE_URL", "")
STEAM_API_KEY = os.environ.get("STEAM_API_KEY", "")  # Получить на https://steamcommunity.com/dev/apikey
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")  # Юзернейм бота (без @)

# ========== БАЗА ДАННЫХ ==========
def get_db():
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL не задан!")
    return psycopg2.connect(DATABASE_URL)

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS steam_link_tokens (
            token TEXT PRIMARY KEY,
            telegram_user_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS steam_accounts (
            telegram_user_id INTEGER PRIMARY KEY,
            steam_id TEXT NOT NULL,
            linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    cur.close()
    conn.close()

# ========== ГЛАВНАЯ СТРАНИЦА ==========
@app.route('/')
def home():
    return "✅ Steam-сервер для бота работает!"

# ========== ПРИВЯЗКА STEAM ==========
@app.route('/api/steam/link')
def steam_link():
    token = request.args.get('token')
    if not token:
        return "❌ Не указан токен", 400
    
    # Проверяем токен
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT telegram_user_id FROM steam_link_tokens WHERE token = %s AND created_at > NOW() - INTERVAL '10 minutes'", (token,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return "❌ Токен недействителен или истёк (10 минут)", 400
    
    user_id = row[0]
    
    # Ссылка для входа в Steam (OpenID)
    steam_login_url = (
        f"https://steamcommunity.com/openid/login?"
        f"openid.ns=http://specs.openid.net/auth/2.0&"
        f"openid.mode=checkid_setup&"
        f"openid.return_to=https://{request.host}/api/steam/callback&"
        f"openid.realm=https://{request.host}&"
        f"openid.identity=http://specs.openid.net/auth/2.0/identifier_select&"
        f"openid.claimed_id=http://specs.openid.net/auth/2.0/identifier_select"
    )
    
    # Сохраняем user_id в сессии (через параметр)
    return redirect(f"{steam_login_url}&state={user_id}")

# ========== КОЛБЭК ОТ STEAM ==========
@app.route('/api/steam/callback')
def steam_callback():
    # Получаем параметры от Steam
    state = request.args.get('state')  # Это user_id
    openid_claimed_id = request.args.get('openid_claimed_id')
    
    if not openid_claimed_id:
        return "❌ Ошибка входа в Steam", 400
    
    # Извлекаем Steam ID из openid_claimed_id
    # Пример: https://steamcommunity.com/openid/id/76561198000000000
    steam_id = openid_claimed_id.split('/')[-1]
    
    if not steam_id:
        return "❌ Не удалось получить Steam ID", 400
    
    # Проверяем, есть ли такой user_id
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM steam_accounts WHERE telegram_user_id = %s", (state,))
    if cur.fetchone():
        cur.execute("UPDATE steam_accounts SET steam_id = %s, linked_at = NOW() WHERE telegram_user_id = %s", (steam_id, state))
    else:
        cur.execute("INSERT INTO steam_accounts (telegram_user_id, steam_id) VALUES (%s, %s)", (state, steam_id))
    conn.commit()
    cur.close()
    conn.close()
    
    # Отправляем уведомление в бот
    try:
        import telegram
        bot = telegram.Bot(token=BOT_TOKEN)
        bot.send_message(
            chat_id=state,
            text=f"✅ *Steam аккаунт привязан!*\n\n🔑 Steam ID: `{steam_id}`\n\nТеперь ты можешь использовать Steam функции.",
            parse_mode="Markdown"
        )
    except Exception as e:
        print(f"⚠️ Не удалось отправить уведомление: {e}")
    
    return f"""
    <html>
        <head><title>Steam привязан</title></head>
        <body style="font-family: Arial; text-align: center; padding: 50px;">
            <h1>✅ Steam привязан!</h1>
            <p>Ваш Steam ID: <b>{steam_id}</b></p>
            <p>Вы можете закрыть эту страницу и вернуться в бота.</p>
            <br>
            <a href="tg://resolve?domain={BOT_USERNAME}">📱 Вернуться в бота</a>
        </body>
    </html>
    """

# ========== API ДЛЯ БОТА (получить Steam ID) ==========
@app.route('/api/steam/get/<int:user_id>')
def get_steam_id(user_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT steam_id FROM steam_accounts WHERE telegram_user_id = %s", (user_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    
    if row:
        return jsonify({"steam_id": row[0]})
    return jsonify({"steam_id": None})

# ========== API ДЛЯ БОТА (создать токен) ==========
@app.route('/api/steam/create_token/<int:user_id>')
def create_token(user_id):
    import secrets
    token = secrets.token_hex(20)
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO steam_link_tokens (token, telegram_user_id) VALUES (%s, %s)", (token, user_id))
    conn.commit()
    cur.close()
    conn.close()
    
    return jsonify({"token": token})

# ========== ЗАПУСК ==========
if __name__ == "__main__":
    init_db()
    print("🚀 Steam-сервер запущен!")
    app.run(host='0.0.0.0', port=5000)