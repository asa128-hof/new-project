import io
import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from app import app, parse_matrix_text, analyze_matrix
from models import db, Matrix, AnalysisResult, MatrixImage
from seed import seed_database


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        db.create_all()
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()

        yield app.test_client()

        db.session.remove()
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()


def test_parse_and_analyze():
    mat = parse_matrix_text("0 1\n0 0")
    res = analyze_matrix(mat)
    assert res == {"above_main": 0, "below_main": 1, "above_side": 1, "below_side": 1}

    with pytest.raises(ValueError):
        parse_matrix_text("")
    with pytest.raises(ValueError):
        parse_matrix_text("1 2\n3")
    with pytest.raises(ValueError):
        parse_matrix_text("1 a\n3 4")
    with pytest.raises(ValueError):
        parse_matrix_text("nan 1\n0 0")


def test_index_get_and_post_without_image(client):
    resp = client.get("/")
    assert resp.status_code == 200

    resp_post = client.post(
        "/",
        data={"matrix_data": "0 1 0\n2 0 3\n0 4 0"},
        follow_redirects=True,
    )
    assert resp_post.status_code == 200
    assert Matrix.query.count() == 1
    assert AnalysisResult.query.count() == 1


def test_post_with_image_and_validation_errors(client):
    fake_img = (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "test.png")
    resp = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": fake_img},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert MatrixImage.query.count() == 1

    bad_mat = client.post("/", data={"matrix_data": "1 2 3"}, follow_redirects=True)
    assert bad_mat.status_code == 200

    bad_ext = client.post(
        "/",
        data={"matrix_data": "0 0\n0 0", "image": (io.BytesIO(b"123"), "virus.exe")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_ext.status_code == 200


def test_seed_database(tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        db.create_all()
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()

    seed_database()
    seed_database()

    with app.app_context():
        assert Matrix.query.count() == 2
        MatrixImage.query.delete()
        AnalysisResult.query.delete()
        Matrix.query.delete()
        db.session.commit()
