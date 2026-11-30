# Документация БД и REST API

## 1. Схема базы данных (SQLite)

БД `src/matrix_storage.db` спроектирована в третьей нормальной форме (3НФ) и включает три таблицы:

1. **`matrices`** — исходные квадратные матрицы:
   - `id` (`INTEGER`, `PK`) — уникальный идентификатор записи;
   - `size_n` (`INTEGER`, `NOT NULL`) — порядок квадратной матрицы N x N;
   - `matrix_json` (`TEXT`, `NOT NULL`) — элементы матрицы в формате JSON;
   - `created_at` (`DATETIME`, `NOT NULL`) — дата и время создания.

2. **`analysis_results`** — результаты подсчёта нулевых элементов (связь `1:1` с `matrices`):
   - `id` (`INTEGER`, `PK`) — идентификатор результата;
   - `matrix_id` (`INTEGER`, `FK -> matrices.id`, `UNIQUE`, `ON DELETE CASCADE`) — внешний ключ на матрицу;
   - `above_main` (`INTEGER`, `NOT NULL`) — количество нулей выше главной диагонали;
   - `below_main` (`INTEGER`, `NOT NULL`) — количество нулей ниже главной диагонали;
   - `above_side` (`INTEGER`, `NOT NULL`) — количество нулей выше побочной диагонали;
   - `below_side` (`INTEGER`, `NOT NULL`) — количество нулей ниже побочной диагонали.

3. **`matrix_images`** — метаданные прикреплённых изображений из хранилища `src/static/uploads/` (связь `1:N` с `matrices`):
   - `id` (`INTEGER`, `PK`) — идентификатор файла;
   - `matrix_id` (`INTEGER`, `FK -> matrices.id`, `ON DELETE CASCADE`) — внешний ключ на матрицу;
   - `original_filename` (`VARCHAR(255)`, `NOT NULL`) — исходное имя загруженного файла;
   - `stored_filename` (`VARCHAR(255)`, `UNIQUE`, `NOT NULL`) — уникальное имя файла (UUID) на диске;
   - `file_path` (`VARCHAR(500)`, `NOT NULL`) — относительный путь к файлу;
   - `file_size` (`INTEGER`, `NOT NULL`) — размер файла в байтах;
   - `uploaded_at` (`DATETIME`, `NOT NULL`) — время загрузки.

---

## 2. Описание REST API

Интерактивная документация Swagger UI доступна при запуске сервера по адресу: `http://127.0.0`.

| Метод | URL | Описание |
| :--- | :--- | :--- |
| `GET` | `/api/matrices` | Получение списка всех матриц (поддерживает параметры `size` и `sort`) |
| `GET` | `/api/matrices/<id>` | Получение одной матрицы и её расчётов по идентификатору |
| `POST` | `/api/matrices` | Создание новой матрицы и вычисление нулевых элементов |
| `PUT` | `/api/matrices/<id>` | Обновление элементов существующей матрицы и пересчёт статистики |
| `DELETE` | `/api/matrices/<id>` | Удаление матрицы, связанных расчётов и файлов изображений |

---

## 3. Примеры запросов и ответов

### 3.1. Создание матрицы (`POST /api/matrices`)
**Запрос:**
```json
{
  "matrix": [,
 ,
    [0, 4, 0]
  ]
}
```

**Ответ (`201 Created`):**
```json
{
  "id": 3,
  "size_n": 3,
  "matrix": [
    [0.0, 1.0, 0.0],
    [2.0, 0.0, 3.0],
    [0.0, 4.0, 0.0]
  ],
  "created_at": "2026-11-30T19:15:00.123456",
  "result": {
    "above_main": 1,
    "below_main": 1,
    "above_side": 1,
    "below_side": 1
  },
  "images": []
}
```

### 3.2. Получение списка матриц (`GET /api/matrices?size=3&sort=id_asc`)
**Ответ (`200 OK`):**
```json
[
  {
    "id": 3,
    "size_n": 3,
    "matrix": [
      [0.0, 1.0, 0.0],
      [2.0, 0.0, 3.0],
      [0.0, 4.0, 0.0]
    ],
    "created_at": "2026-11-30T19:15:00.123456",
    "result": {
      "above_main": 1,
      "below_main": 1,
      "above_side": 1,
      "below_side": 1
    },
    "images": []
  }
]
```

### 3.3. Обновление матрицы (`PUT /api/matrices/3`)
**Запрос:**
```json
{
  "matrix": [,
    [1, 0]
  ]
}
```

**Ответ (`200 OK`):**
```json
{
  "id": 3,
  "size_n": 2,
  "matrix": [
    [0.0, 0.0],
    [1.0, 0.0]
  ],
  "created_at": "2026-11-30T19:15:00.123456",
  "result": {
    "above_main": 1,
    "below_main": 0,
    "above_side": 1,
    "below_side": 1
  },
  "images": []
}
```

### 3.4. Удаление матрицы (`DELETE /api/matrices/3`)
**Ответ (`200 OK`):**
```json
{
  "message": "Матрица #3 удалена"
}
```
