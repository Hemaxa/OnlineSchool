# Лабораторная работа 4. Надёжность интеллектуального сервиса и релиз

**Python Core** · Основной уровень · Python 3.11+ · Теги `lab-4` и `release-1.0`

Пакет восстанавливает анализ после аварийного завершения, сохраняет историю
попыток и передаёт отчёт преподавателю. Решение принимает человек.
Код сдач не выполняется.

[Все работы](../README.md) · [Задание](../assignments/lab_4.pdf) · [Отчёт](REPORT.md) · [Использование ИИ](AI_USAGE.md)

[Установка](#установка) · [Быстрый запуск](#быстрый-запуск) · [Принцип работы](#как-это-работает) · [Структура](#структура-проекта) · [Проверка](#проверка-и-измерения) · [Защита](#на-защите)

## Установка

Выполните команды из `lab_4`. Для каждой лабораторной используйте отдельное окружение.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --no-deps release/online_school_release-1.0.1-py3-none-any.whl
```

Для запуска и тестов достаточно стандартной библиотеки. Вместо `online-school-lab4`
можно вызвать `python -m online_school`. В [release/](release/) лежат готовый wheel
и его контрольная сумма. Текущая сборка **1.0.1** продолжает импорт после
ошибок преобразования времени в UTC, некорректных символов Unicode и слишком
больших чисел. В теге `release-1.0` сохранена исходная сборка **1.0.0**.
Для разработки установите исходники через `python -m pip install -e .`.

## Быстрый запуск

### 1. Приём сдачи и анализ

```bash
online-school-lab4 submit data/submissions.jsonl
online-school-lab4 analyze sub-003 --key review-1
online-school-lab4 report --key review-1
online-school-lab4 history --key review-1
```

На пустой базе принимаются три сдачи и обнаруживается один дубликат.
У `sub-003` заполнена декларация об использовании ИИ. Анализатор нашёл
две разрешённые строки из пяти непустых строк работы. Проверьте цитаты
в `evidence` и `similarity=0.4`. Пока преподаватель не ввёл решение,
`history` возвращает пустой список.

### 2. Решение преподавателя

После изучения отчёта сохраните запрос на уточнение, а затем итог повторного разбора.

```bash
online-school-lab4 decide --key review-1 --teacher-id teacher-1 --outcome needs_clarification --feedback "Поясните выбор sum"
online-school-lab4 decide --key review-1 --teacher-id teacher-1 --outcome no_issue --rationale "Пояснение проверено" --feedback "Работа принята"
online-school-lab4 history --key review-1
```

Оба решения относятся к одному `report_id`. Третье допустимое значение,
`policy_violation`, требует непустого `--rationale`. Каждая команда `decide`
добавляет запись, включая повторную отправку того же текста.

### 3. Выдача результата студенту

```bash
online-school-lab4 student --key review-1 --student-id student-002
```

В ответе будут исходный отчёт и последнее решение с комментарием «Работа принята».
Внутреннее обоснование остаётся в истории преподавателя. Идентификаторы задаются
в CLI, поэтому этот учебный сценарий не обеспечивает аутентификацию.

## Как это работает

База по умолчанию — `release.sqlite3`. Для отдельного эксперимента задавайте
путь перед командой, например `online-school-lab4 --db demo.sqlite3 submit data/submissions.jsonl`.
Для `status`, `report`, `decide`, `history` и `student` вместо `--key КЛЮЧ`
можно указать позиционный `job_id`.

| Параметр `analyze` | По умолчанию | Назначение |
| --- | --- | --- |
| `--key` | Обязателен | По одному ключу на каждую сдачу в порядке перечисления |
| `--analyzer` | `template` | Также доступны `length`, `features`, `declaration` и тестовый `unstable` |
| `--assignments` | [assignments.json](data/assignments.json) | Требования и шаблоны, используется и для `submit` |
| `--config` | [Стандартные параметры](config/retry.json) | До 3 попыток, тайм-аут 10 с, начальная задержка 0,1 с и случайная добавка до 0,05 с |
| `--concurrency-limit` | `3` | Число одновременных анализов, применяется и в `recover` |
| `--queue-limit` | `20` | Максимум новых ожидающих заданий на пакет |

Повтор запроса с прежним ключом возвращает то же задание. Изменение сдачи,
анализатора или конфигурации анализа под тем же ключом вызывает `conflict`.
Для новой попытки после окончательного отказа возьмите другой ключ.
`recover` продолжает незавершённые работы по сохранённой конфигурации.

### Отказы и диагностика

```bash
online-school-lab4 submit data/failures.jsonl
online-school-lab4 analyze demo-ok demo-retry demo-offline demo-broken demo-invalid --key ok --key retry --key offline --key broken --key invalid --analyzer unstable --config config/demo.json
online-school-lab4 status --key retry
online-school-lab4 diagnostics --jsonl
```

В этом примере `analyze` ожидаемо возвращает код `1`. Два задания успешны,
три завершаются ошибками. Всего выполняется три дополнительных попытки.
`diagnostics` показывает события и сводку по всей базе, включая прежние пакеты.
Причину сбоя ищите по `job_id`, `attempt_no` и `error_code`.

### Резервное копирование

```bash
online-school-lab4 backup copy.sqlite3
online-school-lab4 --db restored.sqlite3 restore copy.sqlite3
online-school-lab4 --db restored.sqlite3 report --key review-1
```

Файлы `copy.sqlite3` и `restored.sqlite3` должны быть новыми. Обе команды
проверяют целостность и внешние ключи. Для работы с копией используйте `--db restored.sqlite3`.

## Структура проекта

| Файлы в `src/online_school/` | Назначение |
| --- | --- |
| `parsing.py`, `intake.py`, `models.py` | Приём, валидация и неизменяемые модели |
| `plugins.py`, `declaration.py`, `features.py` | Реестр, проверка результата и анализаторы |
| `policy.py`, `runner.py` | Повторы, задержки, лимиты и восстановление |
| `journal.py`, `backup.py` | SQLite, журнал событий и резервные копии |
| `review.py`, `cli.py` | Решения преподавателя, выдача результата и команды |

## Проверка и измерения

| Тестов | Что проверяется | Результаты |
| ---: | --- | --- |
| 36 | Повторы, обе точки аварии, единственность отчёта, история решений и резервная копия | [Открыть JSON](docs/verification.json) |

```bash
python -m unittest discover -s tests -v
python -m pip check
python scripts/benchmark.py --output local-benchmark.json
python scripts/verify_release.py --output verification.json
```

[Сохранённые замеры](docs/benchmark.json) содержат по три запуска обычной
и смешанной нагрузки. [Автоматическая проверка](docs/verification.json)
выполнялась в новом окружении вне исходного каталога. Для независимого
запуска передайте [инструкцию](docs/CHECK_RELEASE.md) и [бланк](docs/REVIEW_FORM.md).

Для сборки своего wheel из `lab_4` выполните `python -m pip wheel --no-deps . -w dist`.
Сборка требует setuptools. Готовый релиз устанавливается без сети.
Подключение нового анализатора разобрано в [описании API](docs/PLUGIN_API.md).

## На защите

После быстрого запуска воспроизведите две остановки. Команды с `--crash`
намеренно завершаются с кодом `75`. Запускайте их отдельно без `set -e`.
Для новой демонстрации возьмите новые ключи.

```bash
online-school-lab4 analyze sub-001 --key crash-1 --crash before-save
online-school-lab4 status --key crash-1
online-school-lab4 recover
online-school-lab4 analyze sub-002 --key crash-2 --crash after-save
online-school-lab4 status --key crash-2
online-school-lab4 recover
online-school-lab4 recover
```

В первом случае анализ повторится, во втором сохранённый отчёт получит
подтверждение. Последний запуск вернёт `jobs=[]`.

Для изменения требования разрешите строку `print(sum(numbers))`.
В [расширенном шаблоне](data/assignments_extended.json) она уже добавлена.

```bash
online-school-lab4 analyze sub-003 --key extended --assignments data/assignments_extended.json
online-school-lab4 report --key extended
python -m unittest tests.test_review.ReviewTests.test_extended_template_changes_only_new_report -v
```

В новом отчёте доля шаблона увеличится с 0,4 до 0,6. Прежний отчёт
`review-1` останется неизменным. [Схема, переходы и ограничения](REPORT.md)
помогут объяснить поведение исполнителя.

---

[← ЛР 3](../lab_3/README.md) · [Все работы](../README.md)
