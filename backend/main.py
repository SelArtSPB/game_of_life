from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import psycopg2
from psycopg2.extras import RealDictCursor
import json
import asyncio
from typing import List, Dict, Optional
from pydantic import BaseModel
import os

# Модели данных
class BoardCreate(BaseModel):
    name: str
    initial_pattern: List[Dict[str, int]] = []

class BoardResponse(BaseModel):
    id: str
    name: str
    created_at: str
    updated_at: str
    width: int
    height: int
    current_generation: int

class CellUpdate(BaseModel):
    x: int
    y: int
    alive: bool

class CellsUpdate(BaseModel):
    cells: List[CellUpdate]

class StartAutoRequest(BaseModel):
    interval_ms: int = 1000

# Глобальные переменные для управления автоматическим прогоном
auto_run_tasks: Dict[str, asyncio.Task] = {}
auto_run_stop_flags: Dict[str, bool] = {}
websocket_connections: Dict[str, List[WebSocket]] = {}

# Подключение к БД
def get_db_connection():
    database_url = os.getenv("DATABASE_URL", "postgresql://gameoflife:gameoflife@localhost:5432/gameoflife")
    return psycopg2.connect(database_url)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    yield
    # Shutdown - останавливаем все задачи
    for task in auto_run_tasks.values():
        task.cancel()
    auto_run_tasks.clear()
    auto_run_stop_flags.clear()

app = FastAPI(title="Game of Life API", lifespan=lifespan)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================================
# 3.1. Доски
# ============================================================================

@app.post("/boards", response_model=BoardResponse)
async def create_board(board: BoardCreate):
    """Создать новую доску"""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Преобразуем список в JSON
            initial_json = json.dumps(board.initial_pattern)
            
            cur.execute(
                "SELECT create_board(%s, %s::jsonb) as id",
                (board.name, initial_json)
            )
            result = cur.fetchone()
            board_id = result['id']
            
            # Получаем метаданные доски
            cur.execute(
                """
                SELECT id, name, created_at, updated_at, width, height, current_generation
                FROM boards
                WHERE id = %s
                """,
                (board_id,)
            )
            board_data = cur.fetchone()
            conn.commit()
            
            return BoardResponse(
                id=str(board_data['id']),
                name=board_data['name'],
                created_at=board_data['created_at'].isoformat(),
                updated_at=board_data['updated_at'].isoformat(),
                width=board_data['width'],
                height=board_data['height'],
                current_generation=board_data['current_generation']
            )
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.delete("/boards/{board_id}")
async def delete_board(board_id: str):
    """Удалить доску навсегда"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT delete_board(%s)", (board_id,))
            conn.commit()
            
            # Останавливаем автоматический прогон, если запущен
            if board_id in auto_run_tasks:
                auto_run_stop_flags[board_id] = True
                auto_run_tasks[board_id].cancel()
                del auto_run_tasks[board_id]
                if board_id in auto_run_stop_flags:
                    del auto_run_stop_flags[board_id]
            
            return {"message": "Доска удалена"}
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.get("/boards/{board_id}", response_model=BoardResponse)
async def get_board(board_id: str):
    """Получить метаданные доски"""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, name, created_at, updated_at, width, height, current_generation
                FROM boards
                WHERE id = %s
                """,
                (board_id,)
            )
            board_data = cur.fetchone()
            
            if not board_data:
                raise HTTPException(status_code=404, detail="Доска не найдена")
            
            return BoardResponse(
                id=str(board_data['id']),
                name=board_data['name'],
                created_at=board_data['created_at'].isoformat(),
                updated_at=board_data['updated_at'].isoformat(),
                width=board_data['width'],
                height=board_data['height'],
                current_generation=board_data['current_generation']
            )
    except psycopg2.Error as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

# ============================================================================
# 3.2. Управление игрой
# ============================================================================

@app.post("/boards/{board_id}/cells")
async def update_cells(board_id: str, cells_update: CellsUpdate):
    """Массовое изменение клеток"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            for cell in cells_update.cells:
                cur.execute(
                    "SELECT set_cell(%s, %s, %s, %s)",
                    (board_id, cell.x, cell.y, cell.alive)
                )
            conn.commit()
            return {"message": f"Обновлено {len(cells_update.cells)} клеток"}
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.post("/boards/{board_id}/step")
async def step_generation(board_id: str):
    """Выполнить один шаг"""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT step_generation(%s) as generation", (board_id,))
            result = cur.fetchone()
            generation = result['generation']
            conn.commit()
            
            # Отправляем обновление через WebSocket, если есть подключения
            await broadcast_state(board_id)
            
            return {"generation": generation}
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.post("/boards/{board_id}/reset")
async def reset_board(board_id: str):
    """Сбросить доску к исходному состоянию"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT reset_board(%s)", (board_id,))
            conn.commit()
            
            # Отправляем обновление через WebSocket
            await broadcast_state(board_id)
            
            return {"message": "Доска сброшена"}
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.get("/boards/{board_id}/state")
async def get_state(board_id: str):
    """Получить текущее состояние (JSON массив живых клеток)"""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT get_state(%s) as state", (board_id,))
            result = cur.fetchone()
            state_json = result['state']
            
            # Преобразуем jsonb в Python список
            if isinstance(state_json, str):
                state = json.loads(state_json)
            else:
                state = state_json
            
            return {"cells": state}
    except psycopg2.Error as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

# ============================================================================
# 3.3. Автоматический прогон
# ============================================================================

async def auto_run_loop(board_id: str, interval_ms: int):
    """Цикл автоматического прогона"""
    conn = get_db_connection()
    try:
        while not auto_run_stop_flags.get(board_id, False):
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT step_generation(%s)", (board_id,))
                    conn.commit()
                
                # Отправляем обновление через WebSocket
                await broadcast_state(board_id)
                
                await asyncio.sleep(interval_ms / 1000.0)
            except Exception as e:
                print(f"Ошибка в auto_run_loop для доски {board_id}: {e}")
                break
    finally:
        conn.close()
        if board_id in auto_run_stop_flags:
            del auto_run_stop_flags[board_id]
        if board_id in auto_run_tasks:
            del auto_run_tasks[board_id]

@app.post("/boards/{board_id}/start")
async def start_auto_run(board_id: str, request: StartAutoRequest):
    """Запустить автоматические итерации"""
    # Останавливаем предыдущий прогон, если есть
    if board_id in auto_run_tasks:
        auto_run_stop_flags[board_id] = True
        auto_run_tasks[board_id].cancel()
    
    # Запускаем новый прогон
    auto_run_stop_flags[board_id] = False
    task = asyncio.create_task(auto_run_loop(board_id, request.interval_ms))
    auto_run_tasks[board_id] = task
    
    return {"message": f"Автоматический прогон запущен с интервалом {request.interval_ms}ms"}

@app.post("/boards/{board_id}/stop")
async def stop_auto_run(board_id: str):
    """Остановить автоматические итерации"""
    if board_id in auto_run_tasks:
        auto_run_stop_flags[board_id] = True
        auto_run_tasks[board_id].cancel()
        del auto_run_tasks[board_id]
        if board_id in auto_run_stop_flags:
            del auto_run_stop_flags[board_id]
        return {"message": "Автоматический прогон остановлен"}
    else:
        return {"message": "Автоматический прогон не был запущен"}

# ============================================================================
# 3.4. WebSocket
# ============================================================================

async def broadcast_state(board_id: str):
    """Отправить состояние доски всем подключенным WebSocket клиентам"""
    if board_id not in websocket_connections:
        return
    
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT get_state(%s) as state", (board_id,))
            result = cur.fetchone()
            state_json = result['state']
            
            if isinstance(state_json, str):
                state = json.loads(state_json)
            else:
                state = state_json
            
            message = json.dumps({"cells": state})
            
            # Отправляем всем подключенным клиентам
            disconnected = []
            for ws in websocket_connections[board_id]:
                try:
                    await ws.send_text(message)
                except:
                    disconnected.append(ws)
            
            # Удаляем отключенные соединения
            for ws in disconnected:
                websocket_connections[board_id].remove(ws)
    except Exception as e:
        print(f"Ошибка при отправке через WebSocket: {e}")
    finally:
        conn.close()

@app.websocket("/boards/{board_id}/ws")
async def websocket_endpoint(websocket: WebSocket, board_id: str):
    """WebSocket для live-обновлений состояния доски"""
    await websocket.accept()
    
    if board_id not in websocket_connections:
        websocket_connections[board_id] = []
    websocket_connections[board_id].append(websocket)
    
    try:
        # Отправляем начальное состояние
        await broadcast_state(board_id)
        
        # Держим соединение открытым
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if board_id in websocket_connections:
            websocket_connections[board_id].remove(websocket)
            if not websocket_connections[board_id]:
                del websocket_connections[board_id]

# ============================================================================
# Импорт/Экспорт
# ============================================================================

@app.get("/boards/{board_id}/export")
async def export_board(board_id: str):
    """Экспорт доски в JSON"""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Получаем метаданные
            cur.execute(
                """
                SELECT id, name, initial_pattern, current_generation
                FROM boards
                WHERE id = %s
                """,
                (board_id,)
            )
            board_data = cur.fetchone()
            
            if not board_data:
                raise HTTPException(status_code=404, detail="Доска не найдена")
            
            # Получаем текущее состояние
            cur.execute("SELECT get_state(%s) as state", (board_id,))
            state_result = cur.fetchone()
            state_json = state_result['state']
            
            if isinstance(state_json, str):
                current_state = json.loads(state_json)
            else:
                current_state = state_json
            
            return {
                "id": str(board_data['id']),
                "name": board_data['name'],
                "initial_pattern": board_data['initial_pattern'],
                "current_state": current_state,
                "current_generation": board_data['current_generation']
            }
    except psycopg2.Error as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.post("/boards/{board_id}/import")
async def import_board_state(board_id: str, cells: List[Dict[str, int]]):
    """Импорт состояния доски из JSON (массив координат)"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # Очищаем текущее состояние
            cur.execute("DELETE FROM cells WHERE board_id = %s", (board_id,))
            
            # Добавляем новые клетки
            for cell in cells:
                x = cell.get('x')
                y = cell.get('y')
                if x is not None and y is not None:
                    cur.execute(
                        "SELECT set_cell(%s, %s, %s, %s)",
                        (board_id, x, y, True)
                    )
            
            # Обновляем initial_pattern
            cells_json = json.dumps(cells)
            cur.execute(
                "UPDATE boards SET initial_pattern = %s::jsonb, current_generation = 0 WHERE id = %s",
                (cells_json, board_id)
            )
            
            conn.commit()
            
            # Отправляем обновление через WebSocket
            await broadcast_state(board_id)
            
            return {"message": f"Импортировано {len(cells)} клеток"}
    except psycopg2.Error as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.get("/")
async def root():
    """Корневой эндпоинт"""
    return {"message": "Game of Life API", "version": "1.0"}

