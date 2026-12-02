import pytest
import sys
import os

# Чтобы тесты видели app.py
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import app, init_db, DB_PATH

@pytest.fixture
def client():
    # Используем тестовую БД (удаляем старую перед тестами)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    init_db()
    
    app.config['TESTING'] = True
    with app.test_client() as client:
        yield client

def test_user_cannot_read_another_user_task(client):
    # 1. Регистрируем Пользователя А
    client.post('/api/auth/register', json={'username': 'user_a', 'password': 'password123'})
    # Логинимся А
    client.post('/api/auth/login', json={'username': 'user_a', 'password': 'password123'})
    
    # Пользователь А создает задачу
    res = client.post('/api/tasks', json={'title': 'Секретная задача Пети'})
    task_id = res.json['id']
    
    # 2. Выходим и логинимся под Пользователем Б
    client.post('/api/auth/logout')
    client.post('/api/auth/register', json={'username': 'user_b', 'password': 'password123'})
    client.post('/api/auth/login', json={'username': 'user_b', 'password': 'password123'})
    
    # 3. Пользователь Б пытается прочитать задачу Пользователя А
    res = client.get(f'/api/tasks/{task_id}')
    
    # 4. Проверяем, что доступ запрещен (404 или 403)
    # ДО ФИКСА: здесь было бы 200 (успех)
    # ПОСЛЕ ФИКСА: тест проходит (PASS)
    assert res.status_code == 404 or res.status_code == 403

def test_sql_injection_in_search(client):
    client.post('/api/auth/register', json={'username': 'hacker', 'password': 'password123'})
    client.post('/api/auth/login', json={'username': 'hacker', 'password': 'password123'})
    
    # Пытаемся провести SQL-инъекцию
    res = client.get("/api/tasks/search?q=' OR '1'='1")
    
    # Ожидаем, что запрос обработается безопасно (вернет пустой список, а не ошибку)
    assert res.status_code == 200
    assert isinstance(res.json, list)
