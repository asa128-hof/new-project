import json
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from models import Matrix


def build_analytics_report() -> dict:
    """Формирует статистический отчёт и прогноз нулевых элементов с помощью pandas, numpy и scikit-learn."""
    # Загружаем все матрицы из БД в порядке добавления
    matrices = Matrix.query.order_by(Matrix.id.asc()).all()

    # Если база пуста, то возвращаем пустой отчёт с заглушкой для прогноза
    if not matrices:
        return {
            "total_records": 0,
            "statistics": {},
            "prediction": {
                "target_size_n": 4,
                "predicted_total_zeros": 0.0,
                "model": "LinearRegression (insufficient data)",
            },
        }

    # Собираем строки для будущего DataFrame: по одной на каждую матрицу
    rows = []
    for m in matrices:
        # Восстанавливаем матрицу из JSON и считаем базовые метрики через numpy
        arr = np.array(json.loads(m.matrix_json), dtype=float)
        total_zeros = int(np.sum(arr == 0))

        # Результат анализа может отсутствовать, тогда счётчики равны нулю
        res = m.result

        rows.append(
            {
                "id": m.id,
                "size_n": int(m.size_n),
                "elements_count": int(arr.size),
                # Доля нулей от общего числа эл-ов (округлено до 4 знак.)
                "total_zeros": total_zeros,
                "zero_ratio": round(float(total_zeros / arr.size), 4),
                # Среднее и стандартное отклонение значений матрицы
                "mean_value": round(float(np.mean(arr)), 4),
                "std_value": round(float(np.std(arr)), 4),
                # Счётчики нулей относительно диагоналей (если рез-т есть)
                "above_main": int(res.above_main) if res else 0,
                "below_main": int(res.below_main) if res else 0,
            }
        )

    # Превращаем список словарей в DataFrame, тк. с ним удобнее считать статистику
    df = pd.DataFrame(rows)

    # Агрегированная статистика по всем матрицам
    stats = {
        "avg_size_n": round(float(df["size_n"].mean()), 2),
        "avg_total_zeros": round(float(df["total_zeros"].mean()), 2),
        "median_total_zeros": round(float(df["total_zeros"].median()), 2),
        "max_total_zeros": int(df["total_zeros"].max()),
        "avg_zero_ratio": round(float(df["zero_ratio"].mean()), 4),
        "global_mean_element": round(float(df["mean_value"].mean()), 4),
    }

    # Прогноз: сколько нулей будет у матрицы размером max(size_n) + 1
    next_n = int(df["size_n"].max()) + 1

    # Признак: размер матрицы, целевая переменная — количество нулей
    X = df[["size_n"]].values
    y = df["total_zeros"].values

    # Линейную регрессию можно обучить, только если есть хотя бы 2 записи
    # и хотя бы 2 разных размера матриц (иначе прямая не построится)
    if len(df) >= 2 and df["size_n"].nunique() >= 2:
        model = LinearRegression()
        model.fit(X, y)
        # Прогноз может оказаться отрицательным — обрезать до 0
        pred_zeros = max(0.0, float(model.predict(np.array([[next_n]]))[0]))
        model_info = "LinearRegression (scikit-learn)"
    else:
        # Данных недостаточно — грубая оценка: ср. доля нулей*площадь матрицы
        pred_zeros = float(stats["avg_zero_ratio"] * (next_n ** 2))
        model_info = "ZeroRatioBaseline (numpy/pandas)"

    return {
        "total_records": int(len(df)),
        "statistics": stats,
        "prediction": {
            "target_size_n": next_n,
            "predicted_total_zeros": round(pred_zeros, 2),
            "model": model_info,
        },
    }
