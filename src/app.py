import json
import os
import uuid
from math import isfinite

from flasgger import Swagger
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from flask_migrate import Migrate
from werkzeug.utils import secure_filename

from expert_system import count_zeros_stats, run_expert_system
from analytics import build_analytics_report
from models import AnalysisResult, Matrix, MatrixImage, db
from crm_client import MatrixCRMClient

app = Flask(__name__)

# Секретный ключ нужен для работы сессий и flash-сообщений
# В реал. проекте его всегда берут из переменных окружения
app.secret_key = os.environ.get("SECRET_KEY", "dev_matrix_key")

# Определяем пути: корень проекта и папка для хранения загруженных изображений
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")

# Создаем папку uploads, если ее еще нет
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Настройка БД, папки загрузок и лимита размера файла
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "matrix_storage.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # Ограничение: максимум 8 МБ на файл

# Настройки для автоматической генерации док-ции swagger
app.config["SWAGGER"] = {
    "title": "Matrix Storage REST API",
    "uiversion": 3,
    "description": "REST API для управления матрицами, результатами расчётов и аналитикой"
}

# Белый список расширений, которые разрешено загружать
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

# Инициализация расширений: БД, миграций и swagger
db.init_app(app)
Migrate(app, db)
swagger = Swagger(app)

try:
    crm_client = MatrixCRMClient(os.path.join(BASE_DIR, "config.json"))
except Exception as e:
    app.logger.warning("CRM-клиент не инициализирован: %s", e)
    crm_client = None


# Проверяем, что расширение загружаемого файла разрешено
def allowed_file(filename: str) -> bool:
    # rsplit(".", 1) возвращает список из двух эл-ов (например, ['test', 'png'])
    # Берем второй элемент [1] (само расширение) и переводим в нижний регистр
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# Считаем кол-во нулей выше/ниже главн. и побочн. диагоналей
def analyze_matrix(matrix: list[list[float]]) -> dict:
    n = len(matrix)
    above_main = below_main = above_side = below_side = 0

    for i in range(n):
        for j in range(n):
            if matrix[i][j] == 0:
                # Главн. диагональ: i == j (эл-ты на самой диагонали не считаются)
                if i < j:
                    above_main += 1
                elif i > j:
                    below_main += 1

                # Побочная диагональ: i + j == n - 1 (сами эл-ты не считаются)
                if i + j < n - 1:
                    above_side += 1
                elif i + j > n - 1:
                    below_side += 1

    # Возвращаем словарь, который потом распаковывается через **calc
    return {
        "above_main": above_main,
        "below_main": below_main,
        "above_side": above_side,
        "below_side": below_side,
    }


# Превращаем текст из textarea в кв. матрицу чисел (веб)
def parse_matrix_text(raw_text: str) -> list[list[float]]:
    # Разбиваем текст на строки и удаляем пустые строки
    lines = [line.strip() for line in raw_text.strip().splitlines() if line.strip()]
    if not lines:
        raise ValueError("Матрица не может быть пустой")

    # Размер матрицы опред-м по кол-ву строк
    n = len(lines)
    matrix = []

    for line in lines:
        try:
            # Заменяем запятые на точки (для удобства) и разбиваем по пробелам
            row = [float(x) for x in line.replace(",", ".").split()]
        except ValueError:
            raise ValueError("Матрица должна содержать только числа.")

        # Проверяем, что в каждой строке ровно n эл-в (кв матрица)
        if len(row) != n:
            raise ValueError(f"Матрица должна быть квадратной ({n}x{n}).")

        # Отсекаем NaN и бесконечности
        if not all(isfinite(x) for x in row):
            raise ValueError("Матрица содержит недопустимые значения.")

        matrix.append(row)

    return matrix


# Валидация матрицы, пришедшей в json через rest api
def validate_matrix_list(matrix_data) -> list[list[float]]:
    # Проверяем, что пришел непустой список
    if not isinstance(matrix_data, list) or not matrix_data:
        raise ValueError("Поле matrix должно быть непустым двумерным списком.")

    n = len(matrix_data)
    cleaned = []

    for row in matrix_data:
        # Проверяем, что каждый эл-т - это список той же длины n
        if not isinstance(row, list) or len(row) != n:
            raise ValueError(f"Матрица должна быть квадратной ({n}x{n}).")
        try:
            # Пытаемся привести эл-ты к float
            num_row = [float(x) for x in row]
        except (TypeError, ValueError):
            raise ValueError("Элементы матрицы должны быть числами.")

        if not all(isfinite(x) for x in num_row):
            raise ValueError("Матрица содержит недопустимые значения.")

        cleaned.append(num_row)

    return cleaned


# Приводим модель Matrix из БД к виду, удобному для json ответа
def serialize_matrix(m: Matrix) -> dict:
    matrix_list = json.loads(m.matrix_json)
    return {
        "id": m.id,
        "size_n": m.size_n,
        "description": m.description or "",
        "matrix": matrix_list,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "result": {
            "above_main": m.result.above_main,
            "below_main": m.result.below_main,
            "above_side": m.result.above_side,
            "below_side": m.result.below_side,
        } if m.result else None,
        "expert_recommendations": run_expert_system(count_zeros_stats(matrix_list)),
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


def sync_calculation_to_crm(size: int, calc: dict, matrix: list[list[float]] | None = None) -> int | None:
    if not crm_client:
        return None
    deal_id = crm_client.register_calculation(size=size, stats=calc, matrix=matrix)
    if deal_id and sum(calc.values()) >= size:
        crm_client.create_review_task(size=size, deal_id=deal_id)
    return deal_id


# ═ Веб-интерфейс ═
@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        # Получаем данные из формы
        raw_matrix = request.form.get("matrix_data", "")
        uploaded_file = request.files.get("image")

        # Парсим матрицу и считаем статистику
        try:
            matrix = parse_matrix_text(raw_matrix)
            calc = analyze_matrix(matrix)
        except ValueError as e:
            flash(f"Ошибка ввода матрицы: {e}", "error")
            return redirect(url_for("index"))

        # Проверяем, прикреплен ли файл, и если да, то валидно ли его расширение
        has_file = bool(uploaded_file and uploaded_file.filename != "")
        if has_file and not allowed_file(uploaded_file.filename):
            flash("Допустимые форматы изображений: png, jpg, jpeg, gif, webp.", "error")
            return redirect(url_for("index"))

        full_path = None
        try:
            # Сохраняем матрицу в БД, чтобы получить её id
            new_matrix = Matrix(size_n=len(matrix), matrix_json=json.dumps(matrix, ensure_ascii=False))
            db.session.add(new_matrix)
            db.session.flush()  # flush нужен, чтобы получить id до коммита

            # Сохраняем рез-т анализа, привязывая его к матрице по id
            db.session.add(AnalysisResult(matrix_id=new_matrix.id, **calc))

            # Если файл прикреплен, сохраняем его на диск и в БД
            if has_file:
                # Фикс: добавлен индекс [1] перед .lower(), чтобы взять расширение из списка
                ext = uploaded_file.filename.rsplit(".", 1)[1].lower()
                safe_name = secure_filename(uploaded_file.filename)
                original_name = safe_name if "." in safe_name else f"image.{ext}"
                # Генерируем имя файла с помощью uuid (защита от совпадений)
                stored_name = f"{uuid.uuid4().hex}.{ext}"
                full_path = os.path.join(app.config["UPLOAD_FOLDER"], stored_name)
                uploaded_file.save(full_path)

                # Записываем метаданные изображения в БД
                db.session.add(
                    MatrixImage(
                        matrix_id=new_matrix.id,
                        original_filename=original_name,
                        stored_filename=stored_name,
                        file_path=f"uploads/{stored_name}",
                        file_size=os.path.getsize(full_path),
                    )
                )

            # Фиксируем изменения в БД
            db.session.commit()
        except Exception:
            # Если произошла ошибка, то откатываем транзакцию и удаляем файл с диска
            db.session.rollback()
            if full_path and os.path.exists(full_path):
                os.remove(full_path)
            flash("Не удалось сохранить данные. Попробуйте ещё раз.", "error")
            return redirect(url_for("index"))

        sync_calculation_to_crm(size=len(matrix), calc=calc, matrix=matrix)
        flash("Матрица обработана и сохранена!", "success")
        return redirect(url_for("index"))

    # ═ Обработка GET-запроса (отображение списка) ═
    # Получаем параметры фильтрации и сортировки из URL
    size_filter = request.args.get("size", type=int)
    has_img = request.args.get("has_image", default="all")
    sort_by = request.args.get("sort", default="id_asc")

    query = Matrix.query

    # Фильтр по размеру матрицы
    if size_filter:
        query = query.filter(Matrix.size_n == size_filter)

    # Сортировка
    if sort_by == "id_desc":
        query = query.order_by(Matrix.id.desc())
    elif sort_by == "size_desc":
        query = query.order_by(Matrix.size_n.desc(), Matrix.id.asc())
    elif sort_by == "size_asc":
        query = query.order_by(Matrix.size_n.asc(), Matrix.id.asc())
    else:
        query = query.order_by(Matrix.id.asc())

    records = query.all()

    # Фильтр по наличию изображения (вып-тся в Python, т.к. images lazy-связь)
    if has_img == "yes":
        records = [r for r in records if len(r.images) > 0]
    elif has_img == "no":
        records = [r for r in records if len(r.images) == 0]

    # Распаковываем json строки матриц для передачи в шаблон
    for rec in records:
        rec.parsed_matrix = json.loads(rec.matrix_json)
        rec.expert_recommendations = run_expert_system(count_zeros_stats(rec.parsed_matrix))

    # Получаем уникальные размеры матриц для выпадающего списка фильтра
    # Используем r[0], так как query().all() возвращает список кортежей
    sizes = sorted({r[0] for r in db.session.query(Matrix.size_n).all()})

    return render_template(
        "index.html",
        records=records,
        sizes=sizes,
        current_size=size_filter,
        current_has_image=has_img,
        current_sort=sort_by,
    )


# ═ REST API ═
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
      - name: sort
        in: query
        type: string
        enum: [id_asc, id_desc, size_asc, size_desc]
        required: false
    responses:
      200:
        description: Список матриц и результатов расчёта
    """
    # Логика фильтрации и сортировки для API (аналогична веб-интерфейсу)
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


@app.route("/api/matrices", methods=["POST"])
def api_create_matrix():
    """
    Создать новую матрицу и выполнить расчёт нулей
    ---
    tags:
      - Matrices API
    responses:
      201:
        description: Матрица успешно создана
      400:
        description: Ошибка валидации входных данных
    """
    # Получаем JSON из тела запроса
    payload = request.get_json(silent=True) or {}

    try:
        # Валидируем матрицу и считаем статистику
        matrix = validate_matrix_list(payload.get("matrix"))
        calc = analyze_matrix(matrix)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    # Ограничиваем длину описания до 255 символов
    desc = str(payload.get("description", ""))[:255]

    # Создаем запись в БД
    new_m = Matrix(size_n=len(matrix), matrix_json=json.dumps(matrix), description=desc)
    db.session.add(new_m)
    db.session.flush()
    db.session.add(AnalysisResult(matrix_id=new_m.id, **calc))
    db.session.commit()

    sync_calculation_to_crm(size=len(matrix), calc=calc, matrix=matrix)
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
    responses:
      200:
        description: Матрица обновлена и пересчитана
      400:
        description: Ошибка валидации
      404:
        description: Матрица не найдена
    """
    # Находим матрицу по ID
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404

    payload = request.get_json(silent=True) or {}

    try:
        # Поддерживаем два формата: готовый список или текст из формы
        if isinstance(payload.get("matrix_text"), str):
            matrix = parse_matrix_text(payload["matrix_text"])
        else:
            matrix = validate_matrix_list(payload.get("matrix"))
        calc = analyze_matrix(matrix)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    # Обновляем поля матрицы
    m.size_n = len(matrix)
    m.matrix_json = json.dumps(matrix)

    # Обновляем описание, если оно передано
    if "description" in payload:
        m.description = str(payload["description"])[:255]

    # Обновляем рез-ы анализа (создаем, если их не было)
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
    # Находим матрицу по ID
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404

    # Удаляем все связанные файлы изображений с диска
    for img in m.images:
        fpath = os.path.join(app.config["UPLOAD_FOLDER"], img.stored_filename)
        if os.path.exists(fpath):
            os.remove(fpath)

    # Удаляем саму матрицу (рез-ты и картинки удалятся каскадно)
    db.session.delete(m)
    db.session.commit()
    return jsonify({"message": f"Матрица #{matrix_id} удалена"}), 200


@app.route("/api/matrices/<int:matrix_id>", methods=["GET"])
def api_get_matrix(matrix_id: int):
    """Получить одну матрицу по её ID."""
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404
    return jsonify(serialize_matrix(m)), 200


@app.route("/api/matrices/<int:matrix_id>/expert", methods=["GET"])
def api_get_matrix_expert(matrix_id: int):
    """Получить заключение и объяснение экспертной системы для матрицы из БД."""
    m = db.session.get(Matrix, matrix_id)
    if not m:
        return jsonify({"error": "Матрица не найдена"}), 404
    matrix_list = json.loads(m.matrix_json)
    return jsonify({
        "matrix_id": m.id,
        "recommendations": run_expert_system(count_zeros_stats(matrix_list)),
    }), 200


@app.route("/api/analytics", methods=["GET"])
def api_get_analytics():
    """
    Получить статистический отчёт и ML-прогноз (pandas, numpy, scikit-learn)
    ---
    tags:
      - Analytics API
    responses:
      200:
        description: Сводная статистика по матрицам и прогноз количества нулей
    """
    # Вызываем ф-ю аналитики, которая собирает статистику и делает прогноз
    return jsonify(build_analytics_report()), 200


# Синхронизация всех матриц из БД (ЛР 5) с CRM без дублей
@app.route("/api/crm/sync", methods=["POST"])
def api_sync_all_to_crm():
    """
    Синхронизировать все матрицы из хранилища БД (ЛР №5) с CRM без дубликатов
    ---
    tags:
      - CRM Integration API
    responses:
      200:
        description: Результат синхронизации записей из БД в CRM
      503:
        description: CRM-клиент не инициализирован
    """
    if not crm_client:
        return jsonify({"error": "CRM-клиент не инициализирован"}), 503

    # Забираем все матрицы из БД по порядку ID
    records = Matrix.query.order_by(Matrix.id.asc()).all()
    synced = []
    for rec in records:
        # Распаковываем json, считаем нули и кидаем в CRM
        matrix_list = json.loads(rec.matrix_json)
        calc = analyze_matrix(matrix_list)
        deal_id = sync_calculation_to_crm(size=rec.size_n, calc=calc, matrix=matrix_list)
        synced.append({"matrix_id": rec.id, "crm_deal_id": deal_id})

    return jsonify({"total_in_db": len(records), "processed": synced}), 200


# Приём входящего вебхука (событий) от crm битрикс24
@app.route("/api/crm/webhook", methods=["POST"])
def api_crm_incoming_webhook():
    """
    Приём входящего webhook-уведомления от CRM Битрикс24
    ---
    tags:
      - CRM Integration API
    responses:
      200:
        description: Событие от CRM успешно обработано
      400:
        description: Некорректный формат события
    """
    # Берём json из тела запроса (или данные формы)
    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    event = payload.get("event")
    data = payload.get("data", {})

    # Проверяем обязат. поле event
    if not event:
        return jsonify({"error": "Поле 'event' обязательно"}), 400

    # Если передан id матрицы, то дописываем статус от crm в описание в БД
    matrix_id = data.get("matrix_id")
    status_note = data.get("status", "ОБРАБОТАНО В CRM")
    if matrix_id:
        m = db.session.get(Matrix, int(matrix_id))
        if m:
            note = f"[CRM {event}: {status_note}]"
            m.description = f"{m.description} {note}".strip()[:255]
            db.session.commit()

    # Фиксируем приём вебхука в лог-файле crm_sync.log
    if crm_client:
        crm_client._log_exchange(f"INCOMING_WEBHOOK ({event})", "PROCESSED (HTTP 200)")

    return jsonify({"status": "ok", "event": event, "matrix_id": matrix_id}), 200


# Точка входа для локал запуска
if __name__ == "__main__":
    # Создаем таблицы в БД (если их еще нет)
    with app.app_context():
        db.create_all()
    # Запускаем dev-сервер
    app.run(debug=True)
