# Независимая проверка релиза 1.0

[Инструкция к работе](../README.md) · [Бланк проверяющего](REVIEW_FORM.md)

Проверку выполняет другой студент или преподаватель. Для запуска нужны Python
3.11 или новее с `venv` и `pip` и файлы тега `release-1.0`.
После получения файлов подключение к сети не требуется. Команды рассчитаны
на macOS или Linux. Запускайте их в терминале из каталога `lab_4`.
В теге `release-1.0` находится wheel **1.0.0**. Для проверки исправленной
сборки **1.0.1** используйте все файлы из `main` и укажите эту версию в бланке.
Проверяйте каждую версию в отдельном каталоге.

## 1. Автоматический прогон

```bash
python3 --version
python3 scripts/verify_release.py --output verification.json
```

Скрипт сверит SHA-256, создаст временное виртуальное окружение и скопирует
в него wheel, тесты, конфигурации и данные без каталога `src`. Затем установит
пакет с `--no-index --no-deps`, проверит путь импорта и выполнит тесты
и команды релиза. Временный каталог удалится. Локальный `verification.json`
останется у проверяющего. В нём будут реальные команды и коды выхода.

## 2. Проверка вручную вне папки исходников

Откройте новый терминал в `lab_4`. Оставьте переменную `work` до конца проверки.

```bash
work=$(mktemp -d)
cp -R release data config "$work/"
cd "$work"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --no-deps release/*.whl
python -m pip check
online-school-lab4 submit data/submissions.jsonl
online-school-lab4 analyze sub-003 --key review
online-school-lab4 report --key review
online-school-lab4 history --key review
```

Убедитесь, что после анализа список решений пуст и в отчёте есть две цитаты
шаблона. Прочитайте их. Для учебного решения без замечаний выполните команды ниже.

```bash
online-school-lab4 decide --key review --teacher-id reviewer --outcome no_issue --rationale "Сверено с шаблоном" --feedback "Работа принята"
online-school-lab4 student --key review --student-id student-002
```

Проверьте, что студент увидел комментарий и не получил внутреннее обоснование.

## 3. Остановка и восстановление

Команды с `--crash` специально завершают дочерний процесс с кодом `75`.
Выполняйте их по одной без `set -e`. Команда `echo $?` показывает код
предыдущей команды.

```bash
online-school-lab4 analyze sub-001 --key first --crash before-save
echo $?
online-school-lab4 recover
online-school-lab4 analyze sub-002 --key second --crash after-save
echo $?
online-school-lab4 recover
online-school-lab4 diagnostics
online-school-lab4 recover
```

В первом случае ожидается успешная попытка 2, во втором — успешная попытка 1.
Последний `recover` вернёт пустой список заданий. После проверки сохраните
команды, вывод и замечания в [бланке](REVIEW_FORM.md). Приложите полученный
`verification.json`. Избегайте личных данных и секретов в приложениях.
