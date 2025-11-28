-- Создание расширений
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Таблица досок
CREATE TABLE boards (
    id uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    width integer NOT NULL DEFAULT 1000,
    height integer NOT NULL DEFAULT 1000,
    initial_pattern jsonb NOT NULL DEFAULT '[]'::jsonb,
    current_generation bigint NOT NULL DEFAULT 0,
    CONSTRAINT boards_size_check CHECK (width = 1000 AND height = 1000)
);

-- Таблица живых клеток
CREATE TABLE cells (
    board_id uuid NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    x integer NOT NULL,
    y integer NOT NULL,
    PRIMARY KEY (board_id, x, y),
    CONSTRAINT cells_x_check CHECK (x >= 0 AND x < 1000),
    CONSTRAINT cells_y_check CHECK (y >= 0 AND y < 1000)
);

-- Индексы для ускорения запросов
CREATE INDEX idx_cells_board_id ON cells(board_id);
CREATE INDEX idx_cells_coords ON cells(board_id, x, y);

-- Функция для автоматического обновления updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER update_boards_updated_at
    BEFORE UPDATE ON boards
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

