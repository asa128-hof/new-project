from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Matrix(db.Model):
    """Матрица и её метаданные."""
    __tablename__ = "matrices"

    id = db.Column(db.Integer, primary_key=True)
    # Размер матрицы (матрица размерности nxn, храним только одно число)
    size_n = db.Column(db.Integer, nullable=False)
    # Числа матрицы, сериализованные в JSON
    matrix_json = db.Column(db.Text, nullable=False)
    # Дата и время загрузки матрицы
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Результат анализа матрицы (связь 1:1)
    # При удалении матрицы результат удаляется автоматически
    result = db.relationship(
        "AnalysisResult",
        backref="matrix",   # Через result.matrix можно получить саму матрицу
        uselist=False,      # один объект, а не список
        cascade="all, delete-orphan"
    )

    # Изображения, привязанные к матрице (связь 1:N)
    images = db.relationship(
        "MatrixImage",
        backref="matrix",   # Через image.matrix можно получить саму матрицу
        lazy=True,          # загружаются при первом обращении, а не сразу
        cascade="all, delete-orphan"
    )


class AnalysisResult(db.Model):
    """Количество нулей относительно диагоналей матрицы."""
    __tablename__ = "analysis_results"

    id = db.Column(db.Integer, primary_key=True)
    # ID матрицы, к которой относится результат (одна матрица - один результат)
    matrix_id = db.Column(
        db.Integer,
        db.ForeignKey("matrices.id"),
        unique=True,
        nullable=False
    )
    # Кол-во нулей выше главн. диагонали
    above_main = db.Column(db.Integer, nullable=False)
    # Кол-во нулей ниже главн. диагонали
    below_main = db.Column(db.Integer, nullable=False)
    # Кол-во нулей выше побочн. диагонали
    above_side = db.Column(db.Integer, nullable=False)
    # Кол-во нулей ниже побочн. диагонали
    below_side = db.Column(db.Integer, nullable=False)


class MatrixImage(db.Model):
    """Загруженное изображение, связанное с матрицей."""
    __tablename__ = "matrix_images"

    id = db.Column(db.Integer, primary_key=True)
    # ID матрицы, к которой привязано изображение
    matrix_id = db.Column(
        db.Integer,
        db.ForeignKey("matrices.id"),
        nullable=False
    )
    # Имя, которое файл имел у пользователя (исп-ся для отображения)
    original_filename = db.Column(db.String(255), nullable=False)
    # Имя, под которым файл сохранён на диске (uuid +расширение, чтобы имена не совпадали)
    stored_filename = db.Column(db.String(255), unique=True, nullable=False)
    # Путь к файлу для использования в шаблонах
    file_path = db.Column(db.String(500), nullable=False)
    # Размер файла в байтах
    file_size = db.Column(db.Integer, nullable=False)
    # Дата и время загрузки изображения
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)


