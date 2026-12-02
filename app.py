from flask import Flask, request, jsonify, render_template, session
import sqlite3
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash
import secrets

app = Flask(__name__)
# Секретный ключ нужен для работы сессий (куки)
app.secret_key = secrets.token_hex(32) 
DB_PATH = 'tasks.db'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # Создаем таблицу пользователей
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL
    )''')
    
    # Обновляем таблицу задач, добавляя user_id
    c.execute('''CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        priority INTEGER DEFAULT 1,
        completed INTEGER DEFAULT 0,
        created_at TEXT,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )''')
    
    # Создаем тестового пользователя, если его нет
    user = c.execute("SELECT * FROM users WHERE username = 'admin'").fetchone()
    if not user:
        pwd_hash = generate_password_hash('admin123')
        c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", ('admin', pwd_hash))
        admin_id = c.lastrowid
        
        now = datetime.now(timezone.utc).isoformat()
        c.executemany(
            "INSERT INTO tasks (user_id, title, description, priority, completed, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (admin_id, "Купить молоко", "2 литра", 1, 0, now),
                (admin_id, "Позвонить маме", "", 2, 0, now),
                (admin_id, "Сдать отчёт", "до пятницы", 3, 1, now),
            ],
        )
    conn.commit()
    conn.close()

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# --- АУТЕНТИФИКАЦИЯ ---

@app.route('/api/auth/register', methods=['POST'])
def register():
    data = request.get_json() or {}
    username = data.get('username')
    password = data.get('password')
    
    if not username or not password:
        return jsonify({"error": "Username and password required"}), 400
        
    conn = get_db()
    c = conn.cursor()
    try:
        pwd_hash = generate_password_hash(password)
        c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, pwd_hash))
        conn.commit()
        return jsonify({"message": "User created"}), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "User already exists"}), 400
    finally:
        conn.close()

@app.route('/api/auth/login', methods=['POST'])
def login():
    data = request.get_json() or {}
    username = data.get('username')
    password = data.get('password')
    
    conn = get_db()
    c = conn.cursor()
    user = c.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    
    if user and check_password_hash(user['password_hash'], password):
        session['user_id'] = user['id']
        return jsonify({"message": "Logged in"}), 200
    return jsonify({"error": "Invalid credentials"}), 401

@app.route('/api/auth/logout', methods=['POST'])
def logout():
    session.pop('user_id', None)
    return jsonify({"message": "Logged out"}), 200

# --- ОСНОВНЫЕ ЭНДПОИНТЫ (С ЗАЩИТОЙ) ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/tasks', methods=['GET'])
def get_tasks():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    status = request.args.get('status', 'all')
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))

    conn = get_db()
    c = conn.cursor()
    
    # ИСПРАВЛЕНО (IDOR): Добавляем фильтр по user_id
    query = "SELECT * FROM tasks WHERE user_id = ?"
    params = [user_id]
    
    # ИСПРАВЛЕНО (BUG 1a, 1b): Логика статусов
    if status == 'active':
        query += " AND completed = 0"
    elif status == 'completed':
        query += " AND completed = 1"

    # ИСПРАВЛЕНО (BUG 2): Пагинация. Убран минус 1 в LIMIT.
    offset = (page - 1) * per_page
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([per_page, offset])

    rows = c.execute(query, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/tasks/search', methods=['GET'])
def search_tasks():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    q = request.args.get('q', '')
    conn = get_db()
    c = conn.cursor()
    # ИСПРАВЛЕНО (BUG 3): SQL-инъекция. Используем параметризованный запрос
    query = "SELECT * FROM tasks WHERE user_id = ? AND title LIKE ?"
    rows = c.execute(query, (user_id, f'%{q}%')).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/tasks', methods=['POST'])
def create_task():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    title = data.get('title', '').strip()
    
    # ИСПРАВЛЕНО (BUG 4): Валидация на пустой title
    if not title:
        return jsonify({"error": "Title is required"}), 400
        
    description = data.get('description', '')
    priority = data.get('priority', 1)
    created_at = datetime.now(timezone.utc).isoformat()

    conn = get_db()
    c = conn.cursor()
    c.execute(
        "INSERT INTO tasks (user_id, title, description, priority, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, title, description, priority, created_at),
    )
    conn.commit()
    task_id = c.lastrowid
    conn.close()
    # ИСПРАВЛЕНО (BUG 5): Код ответа 201 Created
    return jsonify({"id": task_id, "message": "created"}), 201

@app.route('/api/tasks/<int:task_id>', methods=['PUT'])
def update_task(task_id):
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    conn = get_db()
    c = conn.cursor()
    
    # ИСПРАВЛЕНО (BUG 6): Добавляем WHERE id = ? AND user_id = ? чтобы не обновить чужое
    if 'completed' in data:
        c.execute("UPDATE tasks SET completed = ? WHERE id = ? AND user_id = ?", (data['completed'], task_id, user_id))
    if 'title' in data:
        c.execute("UPDATE tasks SET title = ? WHERE id = ? AND user_id = ?", (data['title'], task_id, user_id))
        
    conn.commit()
    conn.close()
    return jsonify({"message": "updated"})

@app.route('/api/tasks/<int:task_id>', methods=['DELETE'])
def delete_task(task_id):
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    c = conn.cursor()
    # ИСПРАВЛЕНО (BUG 7): Добавляем user_id. 
    c.execute("UPDATE tasks SET completed = 1 WHERE id = ? AND user_id = ?", (task_id, user_id))
    conn.commit()
    conn.close()
    return jsonify({"message": "deleted"})

@app.route('/api/stats', methods=['GET'])
def stats():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    c = conn.cursor()
    # ИСПРАВЛЕНО: Считаем статистику только по задачам текущего пользователя
    total = c.execute("SELECT COUNT(*) FROM tasks WHERE user_id = ?", (user_id,)).fetchone()[0]
    completed = c.execute("SELECT COUNT(*) FROM tasks WHERE completed = 1 AND user_id = ?", (user_id,)).fetchone()[0]
    conn.close()
    
    # ИСПРАВЛЕНО (BUG 8): Переводим в проценты
    rate = (completed / total * 100) if total > 0 else 0
    return jsonify({
        "total": total,
        "completed": completed,
        "active": total - completed,
        "rate": round(rate, 2), # Округляем до 2 знаков
    })

if __name__ == '__main__':
    init_db()
    app.run(debug=False, port=5000) # ИСПРАВЛЕНО (OWASP A05): debug=False в проде
