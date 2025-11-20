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
    from geocoder_classic_osm import load_addresses_from_pbf, ImprovedGeocoder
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
    pbf_path: Optional[str] = Field(None, description="Путь к .osm.pbf файлу")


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
    Загружает данные из .osm.pbf файла и инициализирует геокодер.
    
    По умолчанию загружает из /app/data/open_street_map_data.osm.pbf или PBF_PATH из переменных окружения.
    """
    global _geocoder, _dataframe
    
    try:
        # Определяем путь к PBF файлу
        default_pbf_path = "/app/data/open_street_map_data.osm.pbf"
        pbf_path = request.pbf_path or os.getenv("PBF_PATH", default_pbf_path)
        
        # Проверяем существование файла
        if not os.path.exists(pbf_path):
            raise HTTPException(
                status_code=404,
                detail=f"Файл не найден: {pbf_path}. Убедитесь, что файл .osm.pbf существует."
            )
        
        logger.info(f"Начинаем загрузку данных из PBF файла: {pbf_path}")
        
        # Загружаем данные из PBF файла
        _dataframe = load_addresses_from_pbf(pbf_path)
        
        if _dataframe is None or _dataframe.empty:
            logger.warning("DataFrame пуст после загрузки")
            raise HTTPException(
                status_code=500,
                detail="Не удалось загрузить данные из PBF файла. Файл может быть пустым или поврежденным."
            )
        
        # Создаём геокодер
        _geocoder = ImprovedGeocoder(_dataframe)
        
        records_count = len(_dataframe)
        logger.info(f"Успешно загружено {records_count} записей из {pbf_path}")
        
        return LoadResponse(
            status="success",
            message=f"PBF файл успешно загружен: {pbf_path}",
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
    Автоматическая загрузка данных при старте сервиса из .osm.pbf файла.
    """
    global _geocoder, _dataframe
    
    # Пробуем загрузить из PBF файла (только если не указан явный запрет)
    auto_load_pbf = os.getenv("AUTO_LOAD_PBF", "true").lower() == "true"
    if auto_load_pbf:
        default_pbf_path = "/app/data/open_street_map_data.osm.pbf"
        pbf_path = os.getenv("PBF_PATH", default_pbf_path)
        
        logger.info(f"Попытка автоматической загрузки из PBF файла: {pbf_path}...")
        try:
            if os.path.exists(pbf_path):
                _dataframe = load_addresses_from_pbf(pbf_path)
                if _dataframe is not None and not _dataframe.empty:
                    _geocoder = ImprovedGeocoder(_dataframe)
                    logger.info(f"Автоматическая загрузка из PBF завершена: {len(_dataframe)} записей")
                else:
                    logger.warning("DataFrame пуст после автоматической загрузки из PBF")
            else:
                logger.warning(f"PBF файл не найден: {pbf_path}. Используйте /load для загрузки вручную.")
        except Exception as e:
            logger.warning(f"Не удалось автоматически загрузить из PBF: {e}. Используйте /load для загрузки вручную.")
    else:
        logger.info("Автоматическая загрузка из PBF отключена. Используйте /load для загрузки вручную.")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)