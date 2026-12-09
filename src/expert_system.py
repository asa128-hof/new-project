import json
import os

# Путь к внешнему файлу базы знаний рядом с модулем
RULES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules.json")


def load_rules(filepath=RULES_FILE):
    """Загрузка правил базы знаний из внешнего JSON-файла."""
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def save_rules(rules, filepath=RULES_FILE):
    """Сохранение списка правил во внешний JSON-файл."""
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)


def add_new_rule(rule_id, condition, conclusion, explanation, filepath=RULES_FILE):
    """Добавление нового правила в базу знаний без изменения исходного кода."""
    # Проверяем корректность синтаксиса усл. на тестовом словаре
    test_stats = {
        "n": 2,
        "max_side": 1,
        "total": 0,
        "above_main": 0,
        "below_main": 0,
        "above_sec": 0,
        "below_sec": 0,
    }
    eval(condition, {"__builtins__": {}}, {"s": test_stats})

    rules = load_rules(filepath)
    rules.append({
        "id": rule_id,
        "condition": condition,
        "conclusion": conclusion,
        "explanation": explanation,
    })
    save_rules(rules, filepath)


def count_zeros_stats(matrix):
    """Подсчёт нулей относительно диагоналей"""
    n = len(matrix)
    stats = {
        "n": n,
        "max_side": n * (n - 1) // 2,
        "total": 0,
        "above_main": 0,
        "below_main": 0,
        "above_sec": 0,
        "below_sec": 0,
    }

    for i in range(n):
        for j in range(n):
            if matrix[i][j] == 0:
                stats["total"] += 1
                if i < j:
                    stats["above_main"] += 1
                elif i > j:
                    stats["below_main"] += 1

                if i + j < n - 1:
                    stats["above_sec"] += 1
                elif i + j > n - 1:
                    stats["below_sec"] += 1
    return stats


def run_expert_system(stats, filepath=RULES_FILE):
    """Машина вывода загружает правила из rules.json и формирует объяснение"""
    rules = load_rules(filepath)
    results = []
    fmt_vars = {**stats, "n_sq": stats["n"] ** 2}

    for rule in rules:
        # Вычисляем строковое условие из json
        if eval(rule["condition"], {"__builtins__": {}}, {"s": stats}):
            expl = rule.get("explanation", "Условие выполнено.").format(**fmt_vars)
            msg = (
                f"[{rule['id']}] {rule['conclusion']}\n"
                f"   ↳ Пояснение (почему сработало {rule['id']}): {expl}"
            )
            results.append(msg)

    if not results:
        msg = (
            "[П0] Матрица общ. вида. Рекомендация: использовать "
            "стандартные алгоритмы обработки\n"
            f"   ↳ Пояснение (почему сработало П0): ни одно из правил "
            f"не выполнилось (всего нулей: {stats['total']}, "
            f"выше/ниже главн.: {stats['above_main']}/{stats['below_main']})."
        )
        results.append(msg)
    return results


def main():
    print("ღ Экспертная система анализа матриц по расположению нулей ఌ")

    while True:
        print("\nВыберите действие:")
        print("1. Ввести матрицу")
        print("2. Добавить новое правило в базу знаний")
        print("3. Выйти")
        choice = input("Ваш выбор (1, 2 или 3): ").strip()

        if choice == "3":
            print("Выход из программы. Работа завершена")
            break

        if choice == "2":
            print("\n--- Добавление нового правила в rules.json ---")
            print("Доступные переменные в условии s: s['n'], s['total'], "
                  "s['above_main'], s['below_main'], s['above_sec'], s['below_sec']")
            rule_id = input("Код правила (например, П10): ").strip()
            condition = input("Условие Python (например, s['total'] == 1): ").strip()
            conclusion = input("Вывод и рекомендация: ").strip()
            explanation = input("Пояснение для пользователя: ").strip()
            try:
                add_new_rule(rule_id, condition, conclusion, explanation)
                print(f"Правило [{rule_id}] успешно сохранено в rules.json!")
            except Exception as e:
                print(f"Ошибка в условии правила: {e}")
            continue

        if choice != "1":
            print("Ошибка: выберите 1, 2 или 3")
            continue

        while True:
            try:
                n = int(input("Введите размерность кв. матрицы n: "))
                if n > 0:
                    break
                print("Ошибка: n должна быть больше 0. Пожалуйста, повторите попытку")
            except ValueError:
                print("Ошибка: пожалуйста, введите целое число")

        print("Введите элементы матрицы через пробел (можно дробные числа, например, 1.2):")

        matrix = []
        for i in range(n):
            while True:
                try:
                    row = list(map(float, input(f"Строка {i + 1}: ").split()))
                except ValueError:
                    print("Ошибка: некорректный формат. Пожалуйста, введите числа")
                    continue
                if len(row) != n:
                    print(f"Ошибка: нужно ровно {n} чисел, получено {len(row)}. Попробуйте снова")
                    continue
                matrix.append(row)
                break

        stats = count_zeros_stats(matrix)
        print("\nღ Заключение ЭС ఌ")
        for rec in run_expert_system(stats):
            print(rec)


if __name__ == "__main__":
    main()
