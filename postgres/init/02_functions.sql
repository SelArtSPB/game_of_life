-- ============================================================================
-- ФУНКЦИИ ДЛЯ ИГРЫ ЖИЗНИ
-- ============================================================================

-- Функция для проверки валидности координат
CREATE OR REPLACE FUNCTION validate_coordinates(x integer, y integer)
RETURNS boolean AS $$
BEGIN
    RETURN x >= 0 AND x < 1000 AND y >= 0 AND y < 1000;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- Функция для проверки максимального количества клеток
CREATE OR REPLACE FUNCTION check_max_cells(board_id uuid, new_cells_count integer)
RETURNS void AS $$
DECLARE
    current_count integer;
BEGIN
    SELECT COUNT(*) INTO current_count FROM cells WHERE cells.board_id = check_max_cells.board_id;
    
    IF current_count + new_cells_count > 1000000 THEN
        RAISE EXCEPTION 'Превышен лимит живых клеток: максимум 1 000 000, текущее количество: %', current_count;
    END IF;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.1. create_board(name, initial_json)
-- ============================================================================
CREATE OR REPLACE FUNCTION create_board(
    board_name text,
    initial_json jsonb DEFAULT '[]'::jsonb
)
RETURNS uuid AS $$
DECLARE
    new_board_id uuid;
    cell_record jsonb;
    x_val integer;
    y_val integer;
    cells_count integer;
BEGIN
    -- Валидация входных данных
    IF board_name IS NULL OR trim(board_name) = '' THEN
        RAISE EXCEPTION 'Имя доски не может быть пустым';
    END IF;
    
    -- Подсчёт количества клеток в initial_json
    SELECT jsonb_array_length(initial_json) INTO cells_count;
    
    IF cells_count > 1000000 THEN
        RAISE EXCEPTION 'Превышен лимит живых клеток: максимум 1 000 000';
    END IF;
    
    -- Создание доски
    INSERT INTO boards (name, initial_pattern, current_generation)
    VALUES (board_name, initial_json, 0)
    RETURNING id INTO new_board_id;
    
    -- Добавление живых клеток из initial_json
    FOR cell_record IN SELECT * FROM jsonb_array_elements(initial_json)
    LOOP
        x_val := (cell_record->>'x')::integer;
        y_val := (cell_record->>'y')::integer;
        
        -- Валидация координат
        IF NOT validate_coordinates(x_val, y_val) THEN
            RAISE EXCEPTION 'Некорректные координаты: (%, %)', x_val, y_val;
        END IF;
        
        INSERT INTO cells (board_id, x, y)
        VALUES (new_board_id, x_val, y_val)
        ON CONFLICT (board_id, x, y) DO NOTHING;
    END LOOP;
    
    RETURN new_board_id;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.2. delete_board(board_id)
-- ============================================================================
CREATE OR REPLACE FUNCTION delete_board(board_id_param uuid)
RETURNS void AS $$
BEGIN
    DELETE FROM boards WHERE id = board_id_param;
    -- Клетки удалятся автоматически благодаря CASCADE
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.3. set_cell(board_id, x, y, alive)
-- ============================================================================
CREATE OR REPLACE FUNCTION set_cell(
    board_id_param uuid,
    x_param integer,
    y_param integer,
    alive boolean
)
RETURNS void AS $$
DECLARE
    current_count integer;
BEGIN
    -- Валидация координат
    IF NOT validate_coordinates(x_param, y_param) THEN
        RAISE EXCEPTION 'Некорректные координаты: (%, %)', x_param, y_param;
    END IF;
    
    -- Проверка существования доски
    IF NOT EXISTS (SELECT 1 FROM boards WHERE id = board_id_param) THEN
        RAISE EXCEPTION 'Доска с id % не найдена', board_id_param;
    END IF;
    
    IF alive THEN
        -- Проверка лимита клеток перед добавлением
        SELECT COUNT(*) INTO current_count FROM cells WHERE board_id = board_id_param;
        IF current_count >= 1000000 THEN
            RAISE EXCEPTION 'Превышен лимит живых клеток: максимум 1 000 000';
        END IF;
        
        -- Добавление клетки
        INSERT INTO cells (board_id, x, y)
        VALUES (board_id_param, x_param, y_param)
        ON CONFLICT (board_id, x, y) DO NOTHING;
    ELSE
        -- Удаление клетки
        DELETE FROM cells
        WHERE board_id = board_id_param
          AND x = x_param
          AND y = y_param;
    END IF;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.4. step_generation(board_id) - ГЛАВНАЯ ФУНКЦИЯ
-- ============================================================================
CREATE OR REPLACE FUNCTION step_generation(board_id_param uuid)
RETURNS bigint AS $$
DECLARE
    new_generation bigint;
    new_cells_count integer;
BEGIN
    -- Проверка существования доски
    IF NOT EXISTS (SELECT 1 FROM boards WHERE id = board_id_param) THEN
        RAISE EXCEPTION 'Доска с id % не найдена', board_id_param;
    END IF;
    
    -- Блокировка доски для атомарности операции
    PERFORM pg_advisory_xact_lock(hashtext(board_id_param::text));
    
    -- Создание временной UNLOGGED таблицы для новых клеток
    CREATE TEMP TABLE IF NOT EXISTS temp_new_cells (
        x integer,
        y integer,
        neighbors_count integer
    ) ON COMMIT DROP;
    
    TRUNCATE temp_new_cells;
    
    -- Генерация всех потенциальных клеток (живые + их соседи)
    -- Используем CTE для генерации всех соседних координат
    WITH living_cells AS (
        SELECT x, y
        FROM cells
        WHERE board_id = board_id_param
    ),
    neighbors AS (
        SELECT 
            lc.x + dx AS x,
            lc.y + dy AS y
        FROM living_cells lc
        CROSS JOIN (
            VALUES (-1,-1), (-1,0), (-1,1),
                   (0,-1),          (0,1),
                   (1,-1),  (1,0),  (1,1)
        ) AS offsets(dx, dy)
        WHERE lc.x + dx >= 0 AND lc.x + dx < 1000
          AND lc.y + dy >= 0 AND lc.y + dy < 1000
    ),
    cell_neighbors AS (
        SELECT 
            n.x,
            n.y,
            COUNT(*) AS neighbors_count,
            BOOL_OR(lc.x IS NOT NULL) AS is_alive
        FROM neighbors n
        LEFT JOIN living_cells lc ON n.x = lc.x AND n.y = lc.y
        GROUP BY n.x, n.y
    )
    INSERT INTO temp_new_cells (x, y, neighbors_count)
    SELECT x, y, neighbors_count
    FROM cell_neighbors
    WHERE (
        -- Правило 1: живая клетка выживает при 2-3 соседях
        (is_alive = true AND neighbors_count IN (2, 3))
        OR
        -- Правило 2: мёртвая клетка оживает при 3 соседях
        (is_alive = false AND neighbors_count = 3)
    );
    
    -- Подсчёт новых клеток
    SELECT COUNT(*) INTO new_cells_count FROM temp_new_cells;
    
    -- Проверка лимита
    IF new_cells_count > 1000000 THEN
        RAISE EXCEPTION 'Превышен лимит живых клеток после шага: % клеток', new_cells_count;
    END IF;
    
    -- Атомарная замена клеток в транзакции
    DELETE FROM cells WHERE board_id = board_id_param;
    
    INSERT INTO cells (board_id, x, y)
    SELECT board_id_param, x, y
    FROM temp_new_cells;
    
    -- Обновление поколения
    UPDATE boards
    SET current_generation = current_generation + 1
    WHERE id = board_id_param
    RETURNING current_generation INTO new_generation;
    
    RETURN new_generation;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.5. reset_board(board_id)
-- ============================================================================
CREATE OR REPLACE FUNCTION reset_board(board_id_param uuid)
RETURNS void AS $$
DECLARE
    initial_pattern_data jsonb;
    cell_record jsonb;
    x_val integer;
    y_val integer;
BEGIN
    -- Проверка существования доски
    IF NOT EXISTS (SELECT 1 FROM boards WHERE id = board_id_param) THEN
        RAISE EXCEPTION 'Доска с id % не найдена', board_id_param;
    END IF;
    
    -- Получение исходного паттерна
    SELECT initial_pattern INTO initial_pattern_data
    FROM boards
    WHERE id = board_id_param;
    
    -- Очистка текущих клеток
    DELETE FROM cells WHERE board_id = board_id_param;
    
    -- Восстановление из initial_pattern
    FOR cell_record IN SELECT * FROM jsonb_array_elements(initial_pattern_data)
    LOOP
        x_val := (cell_record->>'x')::integer;
        y_val := (cell_record->>'y')::integer;
        
        -- Валидация координат
        IF validate_coordinates(x_val, y_val) THEN
            INSERT INTO cells (board_id, x, y)
            VALUES (board_id_param, x_val, y_val)
            ON CONFLICT (board_id, x, y) DO NOTHING;
        END IF;
    END LOOP;
    
    -- Сброс счётчика поколения
    UPDATE boards
    SET current_generation = 0
    WHERE id = board_id_param;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 3.6. get_state(board_id)
-- ============================================================================
CREATE OR REPLACE FUNCTION get_state(board_id_param uuid)
RETURNS jsonb AS $$
DECLARE
    result jsonb;
BEGIN
    -- Проверка существования доски
    IF NOT EXISTS (SELECT 1 FROM boards WHERE id = board_id_param) THEN
        RAISE EXCEPTION 'Доска с id % не найдена', board_id_param;
    END IF;
    
    -- Формирование JSON массива живых клеток
    SELECT jsonb_agg(
        jsonb_build_object('x', x, 'y', y)
        ORDER BY x, y
    )
    INTO result
    FROM cells
    WHERE board_id = board_id_param;
    
    -- Если клеток нет, возвращаем пустой массив
    RETURN COALESCE(result, '[]'::jsonb);
END;
$$ LANGUAGE plpgsql;

