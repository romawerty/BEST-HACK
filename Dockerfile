# Используем стандартный образ Python (не slim), который содержит больше библиотек
# python:3.10 уже включает libexpat1, что необходимо для osmium
FROM python:3.10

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

