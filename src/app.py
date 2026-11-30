import json
import os
import uuid
from math import isfinite

from flasgger import Swagger
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from models import AnalysisResult, Matrix, MatrixImage, db

app = Flask(__name__)
# Секретный ключ для сессий и flash-сообщений; в продакшене — из переменной окружения
app.secret_key = os.environ.get("SECRET_KEY", "dev_matrix_key")

# Пути: корень проекта и папка для загруженных изображений
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Настройки БД, загрузки файлов и Swagger
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "matrix_storage.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 МБ
app.config["SWAGGER"] = {
    "title": "Matrix Storage REST API",
    "uiversion": 3,
    "description": "REST API для управления матрицами, результатами расчётов и изображениями"
}

# Разрешённые расширения изображений
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

db.init_app(app)
swagger = Swagger(app)


# Проверяем, что у файла допустимое расширение
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# Считаем количество нулей выше/ниже главной и побочной диагоналей
def analyze_matrix(matrix: list[list[float]]) -> dict:
    n = len(matrix)
    above_main = below_main = above_side = below_side = 0

    for i in range(n):
        for j in range(n):
            if matrix[i][j] == 0:
                # Главная диагональ: i == j — сама диагональ, не считаем
                if i < j:
                    above_main += 1
                elif i > j:
                    below_main += 1

                # Побочная диагональ: i + j == n - 1 — сама диагональ, не считаем
                if i + j < n - 1:
                    above_side += 1
                elif i + j > n - 1:
                    below_side += 1

    return {
        "above_main": above_main,
        "below_main": below_main,
        "above_side": above_side,
        "below_side": below_side,
    }


# Превращаем текст из textarea в квадратную матрицу чисел
def parse_matrix_text(raw_text: str) -> list[list[float]]:
    # Разбиваем на строки, выкидываем пустые
    lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
    if not lines:
        raise ValueError("Матрица не может быть пустой.")

    # Размер матрицы = количество строк; она должна быть квадратной
    n = len(lines)
    matrix = []
    for line in lines:
        try:
            # Запятую тоже принимаем как десятичный разделитель
            row = [float(x) for x in line.replace(",", ".").split()]
        except ValueError:
            raise ValueError("Матрица должна содержать только числа.")

        if len(row) != n:
            raise ValueError(f"Матрица должна быть квадратной ({n}x{n}).")
        # Отсекаем NaN и бесконечности
        if not all(isfinite(x) for x in row):
            raise ValueError("Матрица содержит недопустимые значения.")
        matrix.append(row)

    return matrix


# Валидация матрицы, пришедшей в JSON (REST API)
def validate_matrix_list(matrix_data) -> list[list[float]]:
    if not isinstance(matrix_data, list) or not matrix_data:
        raise ValueError("Поле matrix должно быть непустым двумерным списком.")

    n = len(matrix_data)
    cleaned = []
    for row in matrix_data:
        if not isinstance(row, list) or len(row) != n:
            raise ValueError(f"Матрица должна быть квадратной ({n}x{n}).")
        try:
            num_row = [float(x) for x in row]
        except (TypeError, ValueError):
            raise ValueError("Элементы матрицы должны быть числами.")
        if not all(isfinite(x) for x in num_row):
            raise ValueError("Матрица содержит недопустимые значения.")
        cleaned.append(num_row)

    return cleaned


# Приводим модель Matrix к JSON-виду для ответов API
def serialize_matrix(m: Matrix) -> dict:
    return {
        "id": m.id,
        "size_n": m.size_n,
        "matrix": json.loads(m.matrix_json),
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "result": {
            "above_main": m.result.above_main,
            "below_main": m.result.below_main,
            "above_side": m.result.above_side,
            "below_side": m.result.below_side,
        } if m.result else None,
        "images": [
            {
                "id": img.id,
                "original_filename": img.original_filename,
                "file_path": img.file_path,
                "file_size": img.file_size,
            }
            for img in m.images
        ],
    }


#  Веб-интерфейс

@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        raw_matrix = request.form.get("matrix_data", "")
        uploaded_file = request.files.get("image")

        # 1. Парсим матрицу и считаем статистику
        try:
            matrix = parse_matrix_text(raw_matrix)
            calc = analyze_matrix(matrix)
        except ValueError as e:
            flash(f"Ошибка ввода матрицы: {e}", "error")
            return redirect(url_for("index"))

        # 2. Файл необязателен — проверяем только если его выбрали
        has_file = bool(uploaded_file and uploaded_file.filename != "")
        if has_file and not allowed_file(uploaded_file.filename):
            flash("Допустимые форматы изображений: png, jpg, jpeg, gif, webp.", "error")
            return redirect(url_for("index"))

        # Запоминаем путь к файлу, чтобы удалить его при откате транзакции
        full_path = None
        try:
            # 3. Сохраняем матрицу, чтобы получить id для связанных записей
            new_matrix = Matrix(size_n=len(matrix), matrix_json=json.dumps(matrix, ensure_ascii=False))
            db.session.add(new_matrix)
            db.session.flush()

            # Результат анализа — счётчики нулей
            db.session.add(AnalysisResult(matrix_id=new_matrix.id, **calc))

            # 4. Если файл прикреплён — сохраняем на диск и пишем метаданные
            if has_file:
                # Имя на диске генерим через uuid, чтобы не зависеть от кириллицы/спецсимволов
                ext = uploaded_file.filename.rsplit(".", 1)[1].lower()
                safe_name = secure_filename(uploaded_file.filename)
                original_name = safe_name if "." in safe_name else f"image.{ext}"
                stored_name = f"{uuid.uuid4().hex}.{ext}"
                full_path = os.path.join(app.config["UPLOAD_FOLDER"], stored_name)
                uploaded_file.save(full_path)

                db.session.add(
                    MatrixImage(
                        matrix_id=new_matrix.id,
                        original_filename=original_name,
                        stored_filename=stored_name,
                        file_path=f"uploads/{stored_name}",
                        file_size=os.path.getsize(full_path),
                    )
                )

            db.session.commit()
        except Exception:
            # Если что-то упало — откатываем БД и убираем файл с диска
            db.session.rollback()
            if full_path and os.path.exists(full_path):
                os.remove(full_path)
            flash("Не удалось сохранить данные. Попробуйте ещё раз.", "error")
            return redirect(url_for("index"))

        flash("Матрица обработана и сохранена!", "success")
        return redirect(url_for("index"))

    # 5. GET: фильтрация и сортировка через query-параметры
    size_filter = request.args.get("size", type=int)
    has_img = request.args.get("has_image", default="all")
    sort_by = request.args.get("sort", default="id_asc")

    query = Matrix.query
    if size_filter:
        query = query.filter(Matrix.size_n == size_filter)

    if sort_by == "id_desc":
        query = query.order_by(Matrix.id.desc())
    elif sort_by == "size_desc":
        query = query.order_by(Matrix.size_n.desc(), Matrix.id.asc())
    elif sort_by == "size_asc":
        query = query.order_by(Matrix.size_n.asc(), Matrix.id.asc())
    else:
        query = query.order_by(Matrix.id.asc())

    records = query.all()

    # Фильтр по наличию изображения — делаем в Python, тк relationship подгружается лениво
    if has_img == "yes":
        records = [r for r in records if len(r.images) > 0]
    elif has_img == "no":
        records = [r for r in records if len(r.images) == 0]

    # Распаковываем JSON-матрицу для шаблона
    for rec in records:
        rec.parsed_matrix = json.loads(rec.matrix_json)

    # Уникальные размеры — для выпадающего фильтра
    sizes = sorted({r[0] for r in db.session.query(Matrix.size_n).all()})

    return render_template(
        "index.html",
        records=records,
        sizes=sizes,
        current_size=size_filter,
        current_has_image=has_img,
        current_sort=sort_by,
    )


#  REST API

@app.route("/api/matrices", methods=["GET"])
def api_get_matrices():
    """
    Получить список всех матриц с фильтрацией и сортировкой
    ---
    tags:
      - Matrices API
    parameters:
      - name: size
        in: query
        type: integer
        required: false
        description: Фильтр по размерности N
      - name: sort
        in: query
        type: string
        enum: [id_asc, id_desc, size_asc, size_desc]
        required: false
        description: Порядок сортировки
    responses:
      200:
        description: Список матриц и результатов расчёта
    """
    size_filter = request.args.get("size", type=int)
    sort_by = request.args.get("sort", default="id_asc")

    query = Matrix.query
    if size_filter:
        query = query.filter(Matrix.size_n == size_filter)

    if sort_by == "id_desc":
        query = query.order_by(Matrix.id.desc())
    elif sort_by == "size_desc":
        query = query.order_by(Matrix.size_n.desc())
    elif sort_by == "size_asc":
        query = query.order_by(Matrix.size_n.asc())
    else:
        query = query.order_by(Matrix.id.asc())

    return jsonify([serialize_matrix(m) for m in query.all()]), 200


@app.route("/api/matrices/<int:matrix_id>", methods=["GET"])
def api_get_matrix(matrix_id: int):
    """
    Получить одну матрицу по её ID
    ---
    tags:
      - Matrices API
    parameters:
      - name: matrix_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: Данные матрицы
      404:
        description: Матрица не найдена
    """
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404
    return jsonify(serialize_matrix(m)), 200


@app.route("/api/matrices", methods=["POST"])
def api_create_matrix():
    """
    Создать новую матрицу и выполнить расчёт нулей
    ---
    tags:
      - Matrices API
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - matrix
          properties:
            matrix:
              type: array
              items:
                type: array
                items:
                  type: number
              example: [[0, 1, 0], [2, 0, 3], [0, 4, 0]]
    responses:
      201:
        description: Матрица успешно создана
      400:
        description: Ошибка валидации входных данных
    """
    payload = request.get_json(silent=True) or {}

    # Валидируем присланную матрицу и сразу считаем статистику
    try:
        matrix = validate_matrix_list(payload.get("matrix"))
        calc = analyze_matrix(matrix)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    # Создаём матрицу, затем результат — в одной транзакции
    new_m = Matrix(size_n=len(matrix), matrix_json=json.dumps(matrix))
    db.session.add(new_m)
    db.session.flush()

    db.session.add(AnalysisResult(matrix_id=new_m.id, **calc))
    db.session.commit()

    return jsonify(serialize_matrix(new_m)), 201


@app.route("/api/matrices/<int:matrix_id>", methods=["PUT"])
def api_update_matrix(matrix_id: int):
    """
    Обновить элементы существующей матрицы и пересчитать нули
    ---
    tags:
      - Matrices API
    parameters:
      - name: matrix_id
        in: path
        type: integer
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - matrix
          properties:
            matrix:
              type: array
              items:
                type: array
                items:
                  type: number
              example: [[0, 0], [0, 1]]
    responses:
      200:
        description: Матрица обновлена и пересчитана
      400:
        description: Ошибка валидации
      404:
        description: Матрица не найдена
    """
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404

    payload = request.get_json(silent=True) or {}

    # Принимаем матрицу и как готовый список, и как текст (matrix_text)
    try:
        if isinstance(payload.get("matrix_text"), str):
            matrix = parse_matrix_text(payload["matrix_text"])
        else:
            matrix = validate_matrix_list(payload.get("matrix"))
        calc = analyze_matrix(matrix)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    m.size_n = len(matrix)
    m.matrix_json = json.dumps(matrix)

    # Если результат уже есть — обновляем счётчики, иначе создаём
    if m.result:
        m.result.above_main = calc["above_main"]
        m.result.below_main = calc["below_main"]
        m.result.above_side = calc["above_side"]
        m.result.below_side = calc["below_side"]
    else:
        db.session.add(AnalysisResult(matrix_id=m.id, **calc))

    db.session.commit()
    return jsonify(serialize_matrix(m)), 200


@app.route("/api/matrices/<int:matrix_id>", methods=["DELETE"])
def api_delete_matrix(matrix_id: int):
    """
    Удалить матрицу, её расчёты и связанные файлы изображений
    ---
    tags:
      - Matrices API
    parameters:
      - name: matrix_id
        in: path
        type: integer
        required: true
    responses:
      200:
        description: Запись успешно удалена
      404:
        description: Матрица не найдена
    """
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404

    # Сначала удаляем файлы с диска — если БД упадёт, файлы уже не нужны
    for img in m.images:
        fpath = os.path.join(app.config["UPLOAD_FOLDER"], img.stored_filename)
        if os.path.exists(fpath):
            os.remove(fpath)

    # Результаты и изображения удалятся каскадом (см. models.py)
    db.session.delete(m)
    db.session.commit()

    return jsonify({"message": f"Матрица #{matrix_id} удалена"}), 200


# Точка входа: создаём таблицы (если ещё нет) и запускаем dev-сервер
if __name__ == "__main__":
    with app.app_context():
        db.create_all()

    app.run(debug=True)
