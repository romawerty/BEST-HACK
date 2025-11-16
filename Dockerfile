# Базовый образ Python
FROM python:3.10-slim

# Установка системных зависимостей для curl (healthcheck)
RUN apt-get update && \
    apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Установка рабочей директории
WORKDIR /app

# Копирование requirements.txt и установка Python зависимостей
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копирование всего проекта
COPY . .

# Создание директории для данных (если её нет)
RUN mkdir -p /app/data

# Открытие порта
EXPOSE 8000

# Запуск сервиса
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]

