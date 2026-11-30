import json
import os
import struct
import zlib

from app import app, analyze_matrix
from models import db, Matrix, AnalysisResult, MatrixImage


def create_dummy_png(filepath: str):
    """Создаёт мин/ PNG-файл размером 1x1 пикc."""

    # Один пиксель в формате RGB: байт-фильтр + три байта цвета
    raw_data = b"\x00\xf4\x97\xb2"

    # Заголовок IHDR: ширина, высота, глубина цвета, тип цвета и прочее
    ihdr = struct.pack("!IIBBBBB", 1, 1, 8, 2, 0, 0, 0)

    # Данные пикселя нужно сжать через zlib — этого требует формат PNG
    compressed_data = zlib.compress(raw_data)

    def chunk(name, data):
        """Собирает один чанк PNG: длина + имя + данные + CRC32."""
        return (
            struct.pack("!I", len(data))
            + name
            + data
            + struct.pack("!I", zlib.crc32(name + data) & 0xffffffff)
        )

    # Итоговый PNG: сигнатура + IHDR + IDAT (данные) + IEND (конец файла)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed_data)
        + chunk(b"IEND", b"")
    )

    with open(filepath, "wb") as file:
        file.write(png)


def seed_database():
    """Заполняет базу тестовыми матрицами и картинками, если она пустая."""
    with app.app_context():

        db.create_all()

        # Если в базе уже что-то есть, то второй раз не засеваем
        if Matrix.query.first():
            print("База уже содержит данные.")
            return

        # Пара тестовых матриц с нулями в разных местах
        test_matrices = [
            [
                [0.0, 0.0, 1.0],
                [2.0, 5.0, 0.0],
                [0.0, 3.0, 4.0]
            ],
            [
                [0.0, 1.0],
                [0.0, 0.0]
            ]
        ]

        # На всякий случай, создаём папку загрузок, если её нет
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

        try:
            for idx, mat in enumerate(test_matrices, start=1):

                # Считаем статистику по нулям
                res = analyze_matrix(mat)

                # Сохраняем саму матрицу
                m_obj = Matrix(
                    size_n=len(mat),
                    matrix_json=json.dumps(mat)
                )

                db.session.add(m_obj)
                db.session.flush()  # Нужен id матрицы, чтобы привязать связанные записи

                # Сохраняем рез-тат анализа (распаковываем dict через **res)
                db.session.add(
                    AnalysisResult(
                        matrix_id=m_obj.id,
                        **res
                    )
                )

                # Генерим тестовое изображение и кладём её в папку загрузок
                fname = f"test_matrix_{idx}.png"
                fpath = os.path.join(
                    app.config["UPLOAD_FOLDER"],
                    fname
                )

                create_dummy_png(fpath)

                # Пишем в базу метаданные изображения
                db.session.add(
                    MatrixImage(
                        matrix_id=m_obj.id,
                        original_filename=fname,
                        stored_filename=fname,
                        file_path=f"uploads/{fname}",
                        file_size=os.path.getsize(fpath)
                    )
                )

            db.session.commit()

            print("Тестовые данные успешно добавлены в SQLite!")

        except Exception:
            # Если что-то упало - откат, чтобы база не осталась в полусыром виде
            db.session.rollback()
            print("Ошибка при заполнении базы данных.")
            raise


if __name__ == "__main__":
    seed_database()


