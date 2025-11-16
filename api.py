"""
FastAPI сервис для геокодирования на базе OSM данных.
Использует geocoder_classic_osm.py для алгоритмической логики.
"""
import os
import logging
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import pandas as pd

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Импорт из geocoder_classic_osm.py
try:
    from geocoder_classic_osm import load_addresses_from_db, ImprovedGeocoder
except ImportError as e:
    logger.error(f"Не удалось импортировать модуль geocoder_classic_osm: {e}")
    raise

app = FastAPI(
    title="Geocoding Service",
    description="Сервис геокодирования на базе OSM данных",
    version="1.0.0"
)

# Монтирование статических файлов
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Глобальное хранилище геокодера
_geocoder: Optional[ImprovedGeocoder] = None
_dataframe: Optional[pd.DataFrame] = None


# Pydantic модели для запросов и ответов
class GeocodeRequest(BaseModel):
    """Модель запроса на геокодирование"""
    query: str = Field(..., description="Адрес для геокодирования")
    top_k: int = Field(default=5, ge=1, le=50, description="Количество лучших результатов")


class GeocodeResponse(BaseModel):
    """Модель ответа геокодирования"""
    query: str
    results: List[Dict[str, Any]]
    count: int


class LoadRequest(BaseModel):
    """Модель запроса на загрузку данных"""
    db_host: Optional[str] = Field(None, description="Хост БД")
    db_port: Optional[int] = Field(None, description="Порт БД")
    db_name: Optional[str] = Field(None, description="Имя БД")
    db_user: Optional[str] = Field(None, description="Пользователь БД")
    db_password: Optional[str] = Field(None, description="Пароль БД")
    db_table: Optional[str] = Field(None, description="Имя таблицы в БД")


class LoadResponse(BaseModel):
    """Модель ответа загрузки"""
    status: str
    message: str
    records_loaded: Optional[int] = None


class HealthResponse(BaseModel):
    """Модель ответа health check"""
    status: str


@app.get("/", response_class=HTMLResponse)
async def root():
    """
    Главная страница веб-интерфейса.
    """
    html_path = os.path.join(static_dir, "index.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            from fastapi.responses import Response
            return Response(
                content=f.read(),
                media_type="text/html",
                headers={
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0"
                }
            )
    return HTMLResponse(content="<h1>Геокодер</h1><p>Веб-интерфейс не найден</p>")


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """
    Проверка здоровья сервиса.
    """
    return HealthResponse(status="ok")


@app.post("/load", response_model=LoadResponse)
async def load_data(request: LoadRequest = LoadRequest()):
    """
    Загружает данные из PostgreSQL БД и инициализирует геокодер.
    
    По умолчанию загружает из БД с параметрами из переменных окружения или дефолтными.
    """
    global _geocoder, _dataframe
    
    try:
        # Загрузка из БД
        db_host = request.db_host or os.getenv("DB_HOST", "91.240.87.125")
        db_port = request.db_port or int(os.getenv("DB_PORT", "5432"))
        db_name = request.db_name or os.getenv("DB_NAME", "gisdata")
        db_user = request.db_user or os.getenv("DB_USER", "postgres")
        db_password = request.db_password or os.getenv("DB_PASSWORD", "rBClHtUqnhHWeeBKZvmyoUNWEklidxLm")
        db_table = request.db_table or os.getenv("DB_TABLE", "re_data")
        
        logger.info(f"Начинаем загрузку данных из БД: {db_host}:{db_port}/{db_name}.{db_table}")
        
        _dataframe = load_addresses_from_db(
            host=db_host,
            port=db_port,
            database=db_name,
            user=db_user,
            password=db_password,
            table_name=db_table
        )
        source_info = f"БД: {db_host}:{db_port}/{db_name}.{db_table}"
        
        if _dataframe is None or _dataframe.empty:
            logger.warning("DataFrame пуст после загрузки")
            raise HTTPException(
                status_code=500,
                detail="Не удалось загрузить данные. Проверьте источник данных."
            )
        
        # Создаём геокодер
        _geocoder = ImprovedGeocoder(_dataframe)
        
        records_count = len(_dataframe)
        logger.info(f"Успешно загружено {records_count} записей из {source_info}")
        
        return LoadResponse(
            status="success",
            message=f"Данные успешно загружены из {source_info}",
            records_loaded=records_count
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Ошибка при загрузке данных: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка при загрузке данных: {str(e)}"
        )


@app.post("/geocode", response_model=GeocodeResponse)
async def geocode(request: GeocodeRequest):
    """
    Геокодирует адрес и возвращает топ-K результатов.
    
    Требует предварительной загрузки данных через /load.
    """
    global _geocoder
    
    if _geocoder is None:
        logger.warning("Попытка геокодирования без загруженного геокодера")
        raise HTTPException(
            status_code=503,
            detail="Геокодер не инициализирован. Сначала вызовите /load для загрузки данных."
        )
    
    try:
        logger.info(f"Геокодирование запроса: '{request.query}' (top_k={request.top_k})")
        
        # Вызываем метод geocode геокодера
        # geocode возвращает словарь с "searched_address" и "objects"
        result = _geocoder.geocode(request.query, top_k=request.top_k)
        
        # Извлекаем список объектов из результата
        if result is None:
            objects = []
        elif isinstance(result, dict):
            objects = result.get("objects", [])
        elif isinstance(result, list):
            objects = result
        else:
            objects = []
        
        logger.info(f"Найдено {len(objects)} результатов для запроса: '{request.query}'")
        
        return GeocodeResponse(
            query=request.query,
            results=objects,
            count=len(objects)
        )
        
    except Exception as e:
        logger.error(f"Ошибка при геокодировании: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка при геокодировании: {str(e)}"
        )


@app.on_event("startup")
async def startup_event():
    """
    Автоматическая загрузка данных при старте сервиса из БД.
    """
    global _geocoder, _dataframe
    
    # Пробуем загрузить из БД (только если не указан явный запрет)
    auto_load_db = os.getenv("AUTO_LOAD_DB", "true").lower() == "true"
    if auto_load_db:
        logger.info("Попытка автоматической загрузки из БД...")
        try:
            _dataframe = load_addresses_from_db()
            if _dataframe is not None and not _dataframe.empty:
                _geocoder = ImprovedGeocoder(_dataframe)
                logger.info(f"Автоматическая загрузка из БД завершена: {len(_dataframe)} записей")
            else:
                logger.warning("DataFrame пуст после автоматической загрузки из БД")
        except Exception as e:
            logger.warning(f"Не удалось автоматически загрузить из БД: {e}. Используйте /load для загрузки вручную.")
    else:
        logger.info("Автоматическая загрузка из БД отключена. Используйте /load для загрузки вручную.")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)