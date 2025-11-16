# Geocoding Service

Серверный сервис геокодирования на базе Python и FastAPI, работающий с локальными данными OSM (.osm.pbf).

## Описание

Сервис предоставляет REST API для геокодирования адресов на основе данных OpenStreetMap. Алгоритмическая логика реализована в файле `geocoder_classic_osm.py` и использует собственный алгоритм сопоставления улиц и номеров домов.

## Структура проекта

```
/
  geocoder_classic_osm.py     # Модель + алгоритм (не изменяется)
  api.py                      # FastAPI-сервис
  requirements.txt            # Python зависимости
  Dockerfile                  # Docker образ
  docker-compose.yml          # Docker Compose конфигурация
  data/                       # Папка для PBF файлов
  README.md                   # Документация
```

## Требования

- Docker и Docker Compose
- OSM .pbf файл для геокодирования

## Быстрый старт

### 1. Запуск через Docker Compose

```bash
docker-compose up --build
```

Сервис будет доступен по адресу: http://localhost:8000

### 2. Запуск вручную (без Docker)

```bash
# Установка зависимостей
pip install -r requirements.txt

# Установка системных зависимостей (для Linux)
# sudo apt-get install libosmium2-dev osmium-tool

# Запуск сервиса
uvicorn api:app --host 0.0.0.0 --port 8000
```

## API Endpoints

### GET /health

Проверка здоровья сервиса.

**Ответ:**
```json
{
  "status": "ok"
}
```

### POST /load

Загружает OSM .pbf файл и инициализирует геокодер.

**Запрос:**
```json
{
  "pbf_path": "/app/data/moscow.osm.pbf"
}
```

Или без указания пути (будет использован PBF_PATH из переменных окружения):
```json
{}
```

**Ответ:**
```json
{
  "status": "success",
  "message": "PBF файл успешно загружен",
  "records_loaded": 1234567,
  "pbf_path": "/app/data/moscow.osm.pbf"
}
```

### POST /geocode

Геокодирует адрес и возвращает топ-K результатов.

**Запрос:**
```json
{
  "query": "улица Ленина, 5",
  "top_k": 5
}
```

**Ответ:**
```json
{
  "query": "улица Ленина, 5",
  "results": [
    {
      "address": "...",
      "latitude": 55.7558,
      "longitude": 37.6173,
      "score": 0.95
    }
  ],
  "count": 5
}
```

## Конфигурация

### Переменные окружения

- `PBF_PATH` - путь к PBF файлу (по умолчанию: `/app/data/file.osm.pbf`)

### Docker Compose

В файле `docker-compose.yml` можно изменить:
- Порт сервиса (по умолчанию: `8000`)
- Путь к PBF файлу через переменную `PBF_PATH`
- Путь монтирования данных (по умолчанию: `./data:/app/data`)

## Автоматическая загрузка

При старте контейнера, если переменная окружения `PBF_PATH` указана и файл существует, сервис автоматически загрузит PBF файл. В противном случае используйте endpoint `/load` для ручной загрузки.

## Разработка

### Локальная разработка

```bash
# Установка зависимостей
pip install -r requirements.txt

# Запуск в режиме разработки с автоперезагрузкой
uvicorn api:app --host 0.0.0.0 --port 8000 --reload
```

### Тестирование API

```bash
# Проверка здоровья
curl http://localhost:8000/health

# Загрузка PBF файла
curl -X POST http://localhost:8000/load \
  -H "Content-Type: application/json" \
  -d '{"pbf_path": "/app/data/moscow.osm.pbf"}'

# Геокодирование
curl -X POST http://localhost:8000/geocode \
  -H "Content-Type: application/json" \
  -d '{"query": "улица Ленина, 5", "top_k": 5}'
```

## Производительность

- Загрузка PBF файла выполняется один раз при старте или по запросу `/load`
- Геокодирование выполняется в оперативной памяти и оптимизировано для быстрой работы
- Сервис поддерживает работу с большими файлами (1-5 ГБ)

## Будущие улучшения

- Кеширование результатов геокодирования
- Потоковый режим обработки
- Batch-режим для множественных запросов
- Метрики и мониторинг

## Лицензия

Проект использует данные OpenStreetMap, которые распространяются под лицензией ODbL.

