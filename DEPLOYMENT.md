# Инструкция по развёртыванию

## Быстрый старт

```bash
# Клонирование репозитория (если нужно)
# git clone <repository-url>
# cd "Game of live"

# Запуск всех сервисов одной командой
docker-compose up -d

# Проверка статуса
docker-compose ps

# Просмотр логов
docker-compose logs -f

# Остановка
docker-compose down

# Остановка с удалением данных БД
docker-compose down -v
```

## Что происходит при запуске

1. **PostgreSQL (db)** - создаётся база данных, выполняются SQL скрипты инициализации
2. **Backend (backend)** - запускается FastAPI сервер на порту 8000
3. **Frontend (frontend)** - запускается React приложение на порту 3000
4. **Nginx (nginx)** - опциональный прокси на порту 80

## Доступ к сервисам

После запуска доступны:

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:8000
- **API Docs**: http://localhost:8000/docs (Swagger UI)
- **Nginx**: http://localhost:80 (если используется)

## Использование Nginx

Nginx настроен как прокси для объединения frontend и backend:

- `/` → Frontend (React)
- `/api/*` → Backend API (проксируется на `/`)
- `/boards/*` → WebSocket соединения

Если не нужен Nginx, можно:
1. Закомментировать сервис nginx в `docker-compose.yml`
2. Использовать frontend и backend напрямую

## Проверка работы

### 1. Проверка БД

```bash
# Подключение к PostgreSQL
docker exec -it game_of_life_db psql -U gameoflife -d gameoflife

# Проверка таблиц
\dt

# Проверка функций
\df

# Тест создания доски
SELECT create_board('Test Board', '[{"x": 1, "y": 1}]'::jsonb);
```

### 2. Проверка Backend

```bash
# Проверка здоровья API
curl http://localhost:8000/

# Создание доски
curl -X POST http://localhost:8000/boards \
  -H "Content-Type: application/json" \
  -d '{"name": "Test", "initial_pattern": [{"x": 1, "y": 1}]}'
```

### 3. Проверка Frontend

Откройте http://localhost:3000 в браузере и:
1. Создайте новую доску
2. Кликните на поле для добавления клеток
3. Нажмите "Step" для выполнения шага

## Устранение проблем

### Проблема: Backend не может подключиться к БД

```bash
# Проверьте, что БД запущена
docker-compose ps db

# Проверьте логи
docker-compose logs db
docker-compose logs backend

# Убедитесь, что DATABASE_URL правильный в docker-compose.yml
```

### Проблема: Frontend не может подключиться к Backend

```bash
# Проверьте переменную окружения VITE_API_URL
docker-compose logs frontend

# Убедитесь, что backend доступен
curl http://localhost:8000/
```

### Проблема: Порты заняты

Измените порты в `docker-compose.yml`:

```yaml
ports:
  - "3001:3000"  # Вместо 3000:3000
  - "8001:8000"  # Вместо 8000:8000
```

### Проблема: CORS ошибки

Backend уже настроен на разрешение всех источников. Если проблемы остаются:
1. Используйте Nginx как прокси
2. Или настройте CORS вручную в `backend/main.py`

## Пересборка образов

Если изменили код и нужно пересобрать:

```bash
# Пересборка всех образов
docker-compose build

# Пересборка конкретного сервиса
docker-compose build backend
docker-compose build frontend

# Пересборка и перезапуск
docker-compose up -d --build
```

## Очистка

```bash
# Остановка и удаление контейнеров
docker-compose down

# Удаление контейнеров и volumes (удалит данные БД!)
docker-compose down -v

# Удаление образов
docker-compose down --rmi all

# Полная очистка (контейнеры, volumes, образы)
docker-compose down -v --rmi all
```

## Производственное развёртывание

Для production рекомендуется:

1. Убрать `--reload` из команды backend
2. Использовать production build для frontend
3. Настроить правильные переменные окружения
4. Использовать HTTPS через Nginx
5. Настроить резервное копирование БД

Пример production Dockerfile для frontend:

```dockerfile
FROM node:18-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
```

## Мониторинг

```bash
# Использование ресурсов
docker stats

# Логи в реальном времени
docker-compose logs -f

# Логи конкретного сервиса
docker-compose logs -f backend
docker-compose logs -f frontend
docker-compose logs -f db
```

