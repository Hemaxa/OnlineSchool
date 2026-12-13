# Лабораторные работы по Python

**Python Core · основной уровень · Python 3.11+**

В проекте OnlineSchool каждая лабораторная развивает предыдущую и устанавливается
отдельно. Во всех примерах используются вымышленные сдачи. Код сдач не выполняется.

| Лабораторная работа | Документация | Версия |
| --- | --- | --- |
| [1. Приём работ и расширяемые анализаторы](lab_1/README.md) | [Задание](assignments/lab_1.pdf) · [Отчёт](lab_1/REPORT.md) · [Использование ИИ](lab_1/AI_USAGE.md) | `lab-1` |
| [2. Сходство и оценка качества](lab_2/README.md) | [Задание](assignments/lab_2.pdf) · [Отчёт](lab_2/REPORT.md) · [Использование ИИ](lab_2/AI_USAGE.md) | `lab-2` |
| [3. Конкурентная обработка и состояние системы](lab_3/README.md) | [Задание](assignments/lab_3.pdf) · [Отчёт](lab_3/REPORT.md) · [Использование ИИ](lab_3/AI_USAGE.md) | `lab-3` |

## Установка

У всех трёх пакетов одно имя импорта `online_school`. Для каждой работы создайте
своё окружение в её папке. Пример для третьей лабораторной из корня репозитория.

```bash
cd lab_3
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

## Быстрый запуск

```bash
python -m online_school submit data/submissions.jsonl
python -m online_school analyze sub-001 --key first --analyzer template
python -m online_school status --key first
python -m online_school report --key first
```

Перед переходом к другой лабораторной выполните `deactivate`.
В README каждой работы есть команды для запуска, проверки и демонстрации на защите.

## Проверка и измерения

После установки всех трёх пакетов выполните из корня репозитория.

```bash
(cd lab_1 && .venv/bin/python -m unittest discover -s tests -q)
(cd lab_2 && .venv/bin/python -m unittest discover -s tests -q)
(cd lab_3 && .venv/bin/python -m unittest discover -s tests -q)
python3 tools/check_comments.py
```

В исходниках используются однострочные комментарии с маленькой буквы.
Скрипт проверяет комментарии и отсутствие строк документации в Python-файлах.
Результаты измерений хранятся в каталогах `docs/` соответствующих лабораторных.

## История версий

Работы находятся в ветке `main`. Промежуточный коммит каждой лабораторной
отмечен суффиксом `stage-a`, итоговый — `lab-N`. Тег `lab-1` сохраняет
первоначальную структуру проекта до разделения на папки.
