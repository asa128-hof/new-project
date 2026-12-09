from expert_system import count_zeros_stats, main, run_expert_system


# Тесты БЗ

def test_zero_matrix():
    """Проверка правила П1: нулевая матрица"""
    matrix = [[0, 0, 0], [0, 0, 0], [0, 0, 0]]
    res = run_expert_system(count_zeros_stats(matrix))
    assert any("[П1]" in r for r in res)


def test_diagonal_matrix():
    """Проверка правила П2: диагональная матрица (0 везде, кроме главн. диаг.)"""
    matrix = [[5, 0, 0], [0, 8, 0], [0, 0, 9]]
    res = run_expert_system(count_zeros_stats(matrix))
    assert any("[П2]" in r for r in res)


def test_lower_triangular():
    """Проверка правила П3: нижнетреугольная матрица (нули выше главн. диагонали)"""
    matrix = [[1, 0, 0], [2, 3, 0], [4, 5, 6]]
    res = run_expert_system(count_zeros_stats(matrix))
    assert any("[П3]" in r for r in res)


def test_upper_triangular():
    """Проверка правила П4: верхнетреугольная матрица (нули ниже главн. диагонали)"""
    matrix = [[1, 2, 3], [0, 4, 5], [0, 0, 6]]
    res = run_expert_system(count_zeros_stats(matrix))
    assert any("[П4]" in r for r in res)


def test_sec_triangular():
    """Проверка правил П5 и П6: треугольные матрицы относ. побочн. диагонали"""
    # Нижнетреугольная относ. побочн. (П5)
    matrix_lower = [[0, 0, 1], [0, 2, 3], [4, 5, 6]]
    res_lower = run_expert_system(count_zeros_stats(matrix_lower))
    assert any("[П5]" in r for r in res_lower)

    # Верхнетреугольная относ. побочн. (П6)
    matrix_upper = [[1, 2, 3], [4, 5, 0], [6, 0, 0]]
    res_upper = run_expert_system(count_zeros_stats(matrix_upper))
    assert any("[П6]" in r for r in res_upper)


def test_sparse_and_symmetric():
    """Проверка правил П7 (разреженная) и П8 (симметричное распред-е нулей)"""
    row1 = [0, 0, 0, 1]
    row2 = [0, 0, 2, 0]
    row3 = [0, 3, 0, 0]
    row4 = [4, 0, 0, 0]
    matrix = [row1, row2, row3, row4]
    res = run_expert_system(count_zeros_stats(matrix))
    assert any("[П7]" in r for r in res)
    assert any("[П8]" in r for r in res)


def test_dense_and_general_matrix():
    """Проверка правила П9 и П0."""
    # Плотная матрица без нулей (П9)
    dense = [[1, 2, 3], [4, 5, 6], [7, 8, 9]]
    res_dense = run_expert_system(count_zeros_stats(dense))
    assert any("[П9]" in r for r in res_dense)

    # Матрица общ. вида (ни одно правило не сработало)
    general = [[1, 0, 3], [4, 5, 6], [7, 8, 9]]
    res_general = run_expert_system(count_zeros_stats(general))
    assert any("[П0]" in r for r in res_general)


def test_empty_matrix():
    """Проверка безопасности: пустая матрица не должна ронять программу делением на ноль"""
    res = run_expert_system(count_zeros_stats([]))
    assert any("[П0]" in r for r in res)


# Консольный ввод

def test_main_cli(monkeypatch, capsys):
    """Тестовая имитация пользовательского ввода в консоль и проверка обработки ошибок"""
    # Список того, что "пользователь" введет с клавиатуры по порядку
    inputs = iter([
        "9",      # 1. ошибка выбора пункта меню
        "1",      # 2. выбор "1. Ввести матрицу"
        "abc",    # 3. ошибка формата n
        "0",      # 4. ошибка n <= 0
        "2",      # 5. корректное n = 2
        "1 abc",  # 6. ошибка формата эл-ов (буквы)
        "1",      # 7. Ошибка кол-ва эл-ов
        "1 0",    # 8. Корректная строка 1
        "0 2",    # 9. Корректная строка 2
        "2",      # 10. выбор "2. Выйти"
    ])

    # Подменяем ф-ю input(), чтобы она брала значения из списка
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    # Запуск основной ф-и программы
    main()

    # Перехватываем программный вывод в консоль
    captured = capsys.readouterr()

    # Проверяем, что программа среагировала на неверный пункт меню
    assert "Ошибка: выберите 1 или 2" in captured.out
    # Проверяем, что программа дошла до конца и вывела правильный вердикт
    assert "Диагональная матрица" in captured.out
    # Проверяем, что программа среагировала на ошибки ввода
    assert "Ошибка: пожалуйста, введите целое число" in captured.out
    # Проверяем, что программа корректно завершилась
    assert "Выход из программы" in captured.out
