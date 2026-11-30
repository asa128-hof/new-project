import io
import os
import sys
import pytest

# Добавляем папку src в sys.path, чтобы можно было импортировать app и models
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from app import app, parse_matrix_text, analyze_matrix
from models import db, Matrix, AnalysisResult, MatrixImage
from seed import seed_database


@pytest.fixture
def client(tmp_path):
    """Тестовый клиент Flask с изолированной БД в памяти и временной папкой загрузок"""
    app.config["TESTING"] = True
    # База в памяти — не трогает реальный файл matrix_storage.db
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    # tmp_path - уникальная временная директория на каждый тест, чистится pytest'ом
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        db.create_all()
        yield app.test_client()
        # После теста закрываем сессию и сносим таблицы
        db.session.remove()
        db.drop_all()


def test_parse_and_analyze():
    """Проверяем анализ матрицы и подсчёт нулей отн. диагоналям"""
    # Матрица 2x2: нули на (0,0), (1,0), (1,1). Считаем что где.
    mat = parse_matrix_text("0 1\n0 0")
    res = analyze_matrix(mat)
    assert res == {"above_main": 1, "below_main": 1, "above_side": 1, "below_side": 1}

    # Пустой ввод - ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("")
    # Неквадратная матрица - ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("1 2\n3")
    # Нечисловые значения - ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("1 a\n3 4")
    # NaN - ошибка (isfinite должен отсечь)
    with pytest.raises(ValueError):
        parse_matrix_text("nan 1\n0 0")


def test_index_get_and_post_without_image(client):
    """Главная страница открывается; POST без изображения создаёт матрицу и результат"""
    resp = client.get("/")
    assert resp.status_code == 200

    # Отправляем форму без файла. Изображение необязательне
    resp_post = client.post(
        "/",
        data={"matrix_data": "0 1 0\n2 0 3\n0 4 0"},
        follow_redirects=True,
    )
    assert resp_post.status_code == 200
    # Должны появиться по одной записи в матрицах и рез-ах, без изображения
    assert Matrix.query.count() == 1
    assert AnalysisResult.query.count() == 1


def test_post_with_image_and_validation_errors(client):
    """POST с изображением сохраняется; невалидные данные не роняют приложение"""
    # Фейковый PNG —-содержимое не важно, проверяем только расширение
    fake_img = (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "test.png")
    resp = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": fake_img},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert MatrixImage.query.count() == 1

    # Неверная матрица (неквадратная) должна вернуть 200 с flash-ошибкой, не падать
    bad_mat = client.post("/", data={"matrix_data": "1 2 3"}, follow_redirects=True)
    assert bad_mat.status_code == 200

    # Неверное расширение файла тоже 200 с flash-ошибкой
    bad_ext = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": (io.BytesIO(b"123"), "virus.exe")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_ext.status_code == 200


def test_seed_database(tmp_path):
    """Сид создаёт 2 матрицы; повторный вызов не дублирует данные."""
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    seed_database()
    # Второй вызов уперается в проверку "база уже содержит данные" и ничего не добавляет
    seed_database()
    with app.app_context():
        assert Matrix.query.count() == 2