import json
import os
import uuid
from math import isfinite

from flask import Flask, render_template, request, redirect, url_for, flash
from werkzeug.utils import secure_filename

from models import db, Matrix, AnalysisResult, MatrixImage


app = Flask(__name__)
# Ключ для сессий и flash-сообщений; в продакшене должен приходить из переменной окружения
app.secret_key = os.environ.get("SECRET_KEY", "dev_matrix_key")

# Пути: корень проекта и папка для загруженных изображений
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")

# Создаём папку загрузок, если её ещё нет
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# БД — SQLite-файл рядом с приложением
app.config["SQLALCHEMY_DATABASE_URI"] = (
    "sqlite:///" + os.path.join(BASE_DIR, "matrix_storage.db")
)
# Отключаем уведомления SQLAlchemy об изменениях объектов
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
# Макс размер загружаемого файла — 8 МБ
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

# Разрешённые расширения картинок
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

db.init_app(app)


# Проверяем, что у файла допустимое расширение
def allowed_file(filename: str) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# Считаем кол-во нулей выше/ниже главной и побочной диагоналей
def analyze_matrix(matrix: list[list[float]]) -> dict:
    n = len(matrix)

    above_main = 0  # нули выше главн. диагонали
    below_main = 0  # нули ниже главн. диагонали
    above_side = 0  # нули выше побочн. диагонали
    below_side = 0  # нули ниже побочн. диагонали

    for i in range(n):
        for j in range(n):
            if matrix[i][j] == 0:
                # Главн. диагональ: i == j - сама диагональ, не считаем
                if i < j:
                    above_main += 1
                elif i > j:
                    below_main += 1

                # Побочная диагональ: i + j == n - 1 - сама диагональ, не считаем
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


# Превращаем текст из textarea в кв. матрицу чисел
def parse_matrix_text(raw_text: str) -> list[list[float]]:
    # Разбиваем на строки, выкидываем пустые
    lines = [
        line.strip()
        for line in raw_text.strip().splitlines()
        if line.strip()
    ]

    if not lines:
        raise ValueError("Матрица не может быть пустой.")

    # Размер матрицы определяем по кол-ву строк, она должна быть квадратной
    n = len(lines)
    matrix = []

    for line in lines:
        try:
            # Числа разделены пробелами; запятую принимаем как десятичный разделитель
            row = [
                float(x)
                for x in line.replace(",", ".").split()
            ]
        except ValueError:
            raise ValueError("Матрица должна содержать только числа.")

        # В каждой строке должно быть ровно n чисел
        if len(row) != n:
            raise ValueError(
                f"Матрица должна быть квадратной ({n}x{n})."
            )

        # Отсекаем NaN и бесконечности
        if not all(isfinite(x) for x in row):
            raise ValueError("Матрица содержит недопустимые значения.")

        matrix.append(row)

    return matrix


# Главная страница: показываем форму и историю, обрабатываем отправку
@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        raw_matrix = request.form.get("matrix_data", "")
        uploaded_file = request.files.get("image")

        # 1. Анализируем матрицу, считаем статистику по нулям
        try:
            matrix = parse_matrix_text(raw_matrix)
            calc = analyze_matrix(matrix)
        except ValueError as e:
            flash(f"Ошибка ввода: {e}", "error")
            return redirect(url_for("index"))

        # 2. Загрузка файла необязательна. Проверяем файл только если пользователь его выбрал
        has_file = bool(uploaded_file and uploaded_file.filename != "")
        if has_file and not allowed_file(uploaded_file.filename):
            flash(
                "Допустимые форматы изображений: png, jpg, jpeg, gif, webp.",
                "error"
            )
            return redirect(url_for("index"))

        # Путь к файлу, чтобы удалить его при откате транзакции
        full_path = None

        try:
            # 3. Сохраняем матрицу, чтобы получить её id для связанных записей
            new_matrix = Matrix(
                size_n=len(matrix),
                matrix_json=json.dumps(matrix, ensure_ascii=False)
            )
            db.session.add(new_matrix)
            db.session.flush()  # Нужен id, коммитить рано

            # Результат анализа - счётчики нулей
            new_result = AnalysisResult(
                matrix_id=new_matrix.id,
                above_main=calc["above_main"],
                below_main=calc["below_main"],
                above_side=calc["above_side"],
                below_side=calc["below_side"]
            )
            db.session.add(new_result)

            # 4. Если файл прикреплён, то сохраняем на диск и пишем метаданные в БД
            if has_file:
                # Берём расширение из оригинального имени, а имя генерим через uuid,
                # чтобы избежать коллизий и проблем с кириллицей/спецсимволами
                ext = uploaded_file.filename.rsplit(".", 1)[1].lower()
                safe_name = secure_filename(uploaded_file.filename)
                original_name = safe_name if "." in safe_name else f"image.{ext}"
                stored_name = f"{uuid.uuid4().hex}.{ext}"

                full_path = os.path.join(
                    app.config["UPLOAD_FOLDER"],
                    stored_name
                )
                uploaded_file.save(full_path)
                file_size = os.path.getsize(full_path)

                # Метаданные картинки
                new_image = MatrixImage(
                    matrix_id=new_matrix.id,
                    original_filename=original_name,
                    stored_filename=stored_name,
                    file_path=f"uploads/{stored_name}",
                    file_size=file_size
                )
                db.session.add(new_image)

            db.session.commit()

        except Exception:
            # Если что-то упало, то откатываем БД и убираем файл с диска,
            # чтобы не осталось осиротевших данных
            db.session.rollback()
            if full_path and os.path.exists(full_path):
                os.remove(full_path)

            app.logger.exception("Ошибка сохранения данных")
            flash("Не удалось сохранить данные. Попробуйте ещё раз.", "error")
            return redirect(url_for("index"))

        # Разные сообщения: сохранилась картинка или только матрица
        if has_file:
            flash("Матрица обработана, изображение и метаданные сохранены.", "success")
        else:
            flash("Матрица обработана и сохранена.", "success")

        return redirect(url_for("index"))

    # 5. GET-запрос: подтягиваем все записи в порядке добавления
    records = Matrix.query.order_by(Matrix.id.asc()).all()

    # Матрица хранится в JSON-строке — распаковываем её для шаблона
    for rec in records:
        rec.parsed_matrix = json.loads(rec.matrix_json)

    return render_template("index.html", records=records)


# Точка входа: создаём таблицы (если ещё нет) и запускаем dev-сервер
if __name__ == "__main__":
    with app.app_context():
        db.create_all()

    app.run(debug=True)


