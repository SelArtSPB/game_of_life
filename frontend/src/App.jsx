import React, { useState, useEffect, useRef, useCallback } from 'react'
import axios from 'axios'
import './App.css'

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const BOARD_SIZE = 1000
const CANVAS_SIZE = 800 // Размер canvas для отображения

function App() {
  const [boardId, setBoardId] = useState(null)
  const [boardName, setBoardName] = useState('')
  const [cells, setCells] = useState([])
  const [generation, setGeneration] = useState(0)
  const [isRunning, setIsRunning] = useState(false)
  const [intervalMs, setIntervalMs] = useState(1000)
  const [scale, setScale] = useState(1)
  const [offsetX, setOffsetX] = useState(0)
  const [offsetY, setOffsetY] = useState(0)
  const [isDragging, setIsDragging] = useState(false)
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 })
  
  const canvasRef = useRef(null)
  const wsRef = useRef(null)

  // Загрузка состояния доски
  const loadBoardState = useCallback(async () => {
    if (!boardId) return
    
    try {
      const [stateRes, boardRes] = await Promise.all([
        axios.get(`${API_URL}/boards/${boardId}/state`),
        axios.get(`${API_URL}/boards/${boardId}`)
      ])
      
      setCells(stateRes.data.cells || [])
      setGeneration(boardRes.data.current_generation || 0)
    } catch (error) {
      console.error('Ошибка загрузки состояния:', error)
    }
  }, [boardId])

  // Создание новой доски
  const createBoard = async () => {
    try {
      const response = await axios.post(`${API_URL}/boards`, {
        name: boardName || 'Новая доска',
        initial_pattern: []
      })
      setBoardId(response.data.id)
      setCells([])
      setGeneration(0)
    } catch (error) {
      console.error('Ошибка создания доски:', error)
      alert('Ошибка создания доски: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Удаление доски
  const deleteBoard = async () => {
    if (!boardId) return
    
    if (!confirm('Удалить доску навсегда?')) return
    
    try {
      await axios.delete(`${API_URL}/boards/${boardId}`)
      setBoardId(null)
      setCells([])
      setGeneration(0)
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
    } catch (error) {
      console.error('Ошибка удаления доски:', error)
      alert('Ошибка удаления доски: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Шаг вперед
  const step = async () => {
    if (!boardId) return
    
    try {
      const response = await axios.post(`${API_URL}/boards/${boardId}/step`)
      setGeneration(response.data.generation)
      await loadBoardState()
    } catch (error) {
      console.error('Ошибка выполнения шага:', error)
      alert('Ошибка выполнения шага: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Сброс доски
  const reset = async () => {
    if (!boardId) return
    
    if (!confirm('Сбросить доску к исходному состоянию?')) return
    
    try {
      await axios.post(`${API_URL}/boards/${boardId}/reset`)
      setGeneration(0)
      await loadBoardState()
    } catch (error) {
      console.error('Ошибка сброса доски:', error)
      alert('Ошибка сброса доски: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Запуск/остановка автоматического прогона
  const toggleAutoRun = async () => {
    if (!boardId) return
    
    try {
      if (isRunning) {
        await axios.post(`${API_URL}/boards/${boardId}/stop`)
        setIsRunning(false)
        if (wsRef.current) {
          wsRef.current.close()
          wsRef.current = null
        }
      } else {
        await axios.post(`${API_URL}/boards/${boardId}/start`, {
          interval_ms: intervalMs
        })
        setIsRunning(true)
        connectWebSocket()
      }
    } catch (error) {
      console.error('Ошибка управления автоматическим прогоном:', error)
      alert('Ошибка: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Подключение WebSocket
  const connectWebSocket = useCallback(() => {
    if (!boardId || wsRef.current) return
    
    // Определяем URL для WebSocket
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsHost = API_URL.replace(/^https?:\/\//, '').replace(/^http:\/\//, '')
    const wsUrl = `${wsProtocol}//${wsHost}/boards/${boardId}/ws`
    
    const ws = new WebSocket(wsUrl)
    
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data)
      setCells(data.cells || [])
    }
    
    ws.onerror = (error) => {
      console.error('WebSocket error:', error)
    }
    
    ws.onclose = () => {
      wsRef.current = null
    }
    
    wsRef.current = ws
  }, [boardId])

  // Обработка клика по canvas
  const handleCanvasClick = async (event) => {
    if (!boardId) return
    
    const canvas = canvasRef.current
    const rect = canvas.getBoundingClientRect()
    const x = event.clientX - rect.left
    const y = event.clientY - rect.top
    
    // Преобразуем координаты canvas в координаты доски
    const boardX = Math.floor((x - offsetX) / scale)
    const boardY = Math.floor((y - offsetY) / scale)
    
    if (boardX < 0 || boardX >= BOARD_SIZE || boardY < 0 || boardY >= BOARD_SIZE) {
      return
    }
    
    // Проверяем, есть ли уже клетка в этой позиции
    const cellExists = cells.some(c => c.x === boardX && c.y === boardY)
    
    try {
      await axios.post(`${API_URL}/boards/${boardId}/cells`, {
        cells: [{
          x: boardX,
          y: boardY,
          alive: !cellExists
        }]
      })
      await loadBoardState()
    } catch (error) {
      console.error('Ошибка изменения клетки:', error)
      alert('Ошибка: ' + (error.response?.data?.detail || error.message))
    }
  }

  // Обработка перетаскивания
  const handleMouseDown = (event) => {
    setIsDragging(true)
    setDragStart({ x: event.clientX - offsetX, y: event.clientY - offsetY })
  }

  const handleMouseMove = (event) => {
    if (isDragging) {
      setOffsetX(event.clientX - dragStart.x)
      setOffsetY(event.clientY - dragStart.y)
    }
  }

  const handleMouseUp = () => {
    setIsDragging(false)
  }

  // Обработка колесика мыши для масштабирования
  const handleWheel = (event) => {
    event.preventDefault()
    const delta = event.deltaY > 0 ? 0.9 : 1.1
    setScale(prev => Math.max(0.1, Math.min(10, prev * delta)))
  }

  // Отрисовка canvas
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    
    const ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    
    // Рисуем сетку
    ctx.strokeStyle = '#333'
    ctx.lineWidth = 1
    const gridStep = scale * 10
    if (gridStep > 2) {
      for (let x = -offsetX % gridStep; x < canvas.width; x += gridStep) {
        ctx.beginPath()
        ctx.moveTo(x, 0)
        ctx.lineTo(x, canvas.height)
        ctx.stroke()
      }
      for (let y = -offsetY % gridStep; y < canvas.height; y += gridStep) {
        ctx.beginPath()
        ctx.moveTo(0, y)
        ctx.lineTo(canvas.width, y)
        ctx.stroke()
      }
    }
    
    // Рисуем живые клетки
    ctx.fillStyle = '#00ff00'
    cells.forEach(cell => {
      const x = cell.x * scale + offsetX
      const y = cell.y * scale + offsetY
      
      if (x >= -scale && x <= canvas.width + scale && 
          y >= -scale && y <= canvas.height + scale) {
        ctx.fillRect(x, y, scale, scale)
      }
    })
  }, [cells, scale, offsetX, offsetY])

  // Загрузка состояния при изменении boardId
  useEffect(() => {
    if (boardId) {
      loadBoardState()
    }
  }, [boardId, loadBoardState])

  return (
    <div className="app">
      <div className="sidebar">
        <h1>Игра Жизни</h1>
        
        <div className="section">
          <h2>Доска</h2>
          {!boardId ? (
            <div>
              <input
                type="text"
                placeholder="Имя доски"
                value={boardName}
                onChange={(e) => setBoardName(e.target.value)}
                className="input"
              />
              <button onClick={createBoard} className="button button-primary">
                Создать доску
              </button>
            </div>
          ) : (
            <div>
              <p>Доска: {boardName || 'Без имени'}</p>
              <p>Поколение: {generation}</p>
              <p>Клеток: {cells.length}</p>
              <button onClick={deleteBoard} className="button button-danger">
                Удалить доску
              </button>
            </div>
          )}
        </div>

        {boardId && (
          <>
            <div className="section">
              <h2>Управление</h2>
              <button onClick={step} className="button" disabled={isRunning}>
                Step
              </button>
              <button 
                onClick={toggleAutoRun} 
                className={`button ${isRunning ? 'button-danger' : 'button-primary'}`}
              >
                {isRunning ? 'Stop' : 'Start'}
              </button>
              <button onClick={reset} className="button" disabled={isRunning}>
                Reset
              </button>
            </div>

            <div className="section">
              <h2>Настройки</h2>
              <label>
                Интервал (мс):
                <input
                  type="number"
                  value={intervalMs}
                  onChange={(e) => setIntervalMs(parseInt(e.target.value) || 1000)}
                  min="10"
                  max="10000"
                  className="input"
                  disabled={isRunning}
                />
              </label>
              <label>
                Масштаб: {scale.toFixed(2)}x
                <input
                  type="range"
                  min="0.1"
                  max="10"
                  step="0.1"
                  value={scale}
                  onChange={(e) => setScale(parseFloat(e.target.value))}
                  className="slider"
                />
              </label>
            </div>
          </>
        )}
      </div>

      <div className="canvas-container">
        <canvas
          ref={canvasRef}
          width={CANVAS_SIZE}
          height={CANVAS_SIZE}
          onClick={handleCanvasClick}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseUp}
          onWheel={handleWheel}
          className="canvas"
        />
        <div className="canvas-info">
          Размер поля: {BOARD_SIZE}×{BOARD_SIZE} | 
          Масштаб: {scale.toFixed(2)}x | 
          Смещение: ({Math.floor(offsetX)}, {Math.floor(offsetY)})
        </div>
      </div>
    </div>
  )
}

export default App

