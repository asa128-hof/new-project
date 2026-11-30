from seed import seed_database
from models import AnalysisResult, Matrix, MatrixImage, db
from app import analyze_matrix, app, parse_matrix_text
import io
import os
import sys
import pytest

# Добавляем src в путь, чтобы импорты app/models/seed работали из папки tests
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))


@pytest.fixture
def client(tmp_path):
    """Тестовый клиент Flask с временной папкой для загрузок и чистой БД."""
    app.config["TESTING"] = True
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        db.create_all()
        # Чистим таблицы в правильном порядке — сначала те, что ссылаются на matrices
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()

        yield app.test_client()

        # Прибираемся после теста
        db.session.remove()
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()


def test_parse_and_analyze():
    """Парсинг текста в матрицу и подсчёт нулей относительно диагоналей."""
    # Матрица 2x2: нули в (0,0), (1,0), (1,1)
    mat = parse_matrix_text("0 1\n0 0")
    res = analyze_matrix(mat)
    assert res == {"above_main": 0, "below_main": 1, "above_side": 1, "below_side": 1}

    # Пустой ввод — ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("")
    # Неквадратная матрица — ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("1 2\n3")
    # Нечисловые значения — ошибка
    with pytest.raises(ValueError):
        parse_matrix_text("1 a\n3 4")
    # NaN должен отсекаться проверкой isfinite
    with pytest.raises(ValueError):
        parse_matrix_text("nan 1\n0 0")


def test_index_web_filters_and_post(client):
    """POST с изображением, фильтры на GET и невалидные данные."""
    # Фейковый PNG — содержимое не важно, проверяется только расширение
    fake_img = (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "test.png")
    resp = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": fake_img},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert MatrixImage.query.count() == 1

    # Проверяем разные комбинации фильтров — главное, чтобы не падало
    assert client.get("/?size=2&has_image=yes&sort=id_desc").status_code == 200
    assert client.get("/?has_image=no&sort=size_desc").status_code == 200
    assert client.get("/?sort=size_asc").status_code == 200

    # Неквадратная матрица — должна вернуть 200 с flash-ошибкой
    assert client.post("/", data={"matrix_data": "1 2 3"}, follow_redirects=True).status_code == 200

    # Запрещённое расширение — тоже 200 с flash-ошибкой
    bad_ext = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": (io.BytesIO(b"123"), "bad.exe")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_ext.status_code == 200


def test_rest_api_crud(client):
    """Полный CRUD через REST API: create, read, update, delete."""
    matrix_3x3 = [
        list((0, 1, 0)),
        list((2, 0, 3)),
        list((0, 4, 0)),
    ]

    # CREATE
    create_resp = client.post("/api/matrices", json={"matrix": matrix_3x3})
    assert create_resp.status_code == 201
    created = create_resp.get_json()
    mid = created["id"]
    assert created["result"]["above_main"] == 1

    # Пустая матрица — 400
    assert client.post("/api/matrices", json={"matrix": []}).status_code == 400

    # READ: список с фильтром и сортировкой
    list_resp = client.get("/api/matrices?size=3&sort=size_desc")
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()) == 1

    # READ: одна запись и несуществующий id
    one_resp = client.get(f"/api/matrices/{mid}")
    assert one_resp.status_code == 200
    assert client.get("/api/matrices/999999").status_code == 404

    # UPDATE: меняем на 2x2
    matrix_2x2 = [
        list((0, 0)),
        list((1, 0)),
    ]

    put_resp = client.put(f"/api/matrices/{mid}", json={"matrix": matrix_2x2})
    assert put_resp.status_code == 200
    updated = put_resp.get_json()
    assert updated["size_n"] == 2
    assert updated["result"]["below_main"] == 0

    # UPDATE: невалидные данные и несуществующий id
    assert client.put(f"/api/matrices/{mid}", json={"matrix": "bad"}).status_code == 400
    assert client.put("/api/matrices/999999", json={"matrix": []}).status_code == 404

    # DELETE: успешное удаление и повторное — 404
    del_resp = client.delete(f"/api/matrices/{mid}")
    assert del_resp.status_code == 200
    assert client.delete(f"/api/matrices/{mid}").status_code == 404


def test_seed_database(tmp_path):
    """Сид создаёт 2 матрицы; повторный вызов не дублирует данные."""
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        db.create_all()
        # Чистим таблицы, чтобы сид работал с пустой базой
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()

    seed_database()
    # Второй вызов должен упереться в проверку "база уже содержит данные"
    seed_database()

    with app.app_context():
        assert Matrix.query.count() == 2
        # Прибираемся после теста
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()


# Проверяем эндпоинт ML-аналитики и прогноза нулей (/api/analytics)
def test_analytics_endpoint(client):
    # 1. Сначала дергаем аналитику на пустой базе — должно вернуть 0 записей и не упасть
    empty_resp = client.get("/api/analytics")
    assert empty_resp.status_code == 200
    assert empty_resp.get_json()["total_records"] == 0

    # 2. Добавляем через API две матрицы разных размеров (2x2 и 3x3),
    # чтобы хватило точек для обучения линейной регрессии (LinearRegression)
    client.post("/api/matrices", json={"matrix": [list((0, 1)), list((0, 0))]})
    client.post("/api/matrices", json={"matrix": [list((0, 1, 0)), list((2, 0, 3)), list((0, 4, 0))]})

    # 3. Запрашиваем сводку и проверяем, что посчиталась статистика и прогноз для 4x4
    resp = client.get("/api/analytics")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["total_records"] == 2
    assert data["prediction"]["target_size_n"] == 4
    assert "LinearRegression" in data["prediction"]["model"]
