"""Каталог заранее размеченных источников. Совпадение только по полному входу."""

from pathlib import Path

from schema import ExtractionV1
from storage import digest

RECIPES = "Рецепты"
DESIGN = "Дизайн"
OPS = "DevOps"
GROUPS = {"recipes": RECIPES, "devops": OPS, "design": DESIGN}
DEMO = Path(__file__).parent / "demo"
catalog = []


def example(
    topic,
    title,
    text,
    ingredients=(),
    image=None,
    minutes=None,
    partial=False,
    steps=(),
):
    data = (DEMO / (image + ".png")).read_bytes() if image else None
    facts = []

    def evidence(quote):
        ref = "e" + str(len(facts) + 1)
        facts.append(
            {"id": ref, "source_id": "image-1" if image else "text-1", "text": quote}
        )
        return ref

    evidence(text)
    rows = []
    for spec in ingredients:
        name, role, amount = (spec.split("|") + ["", ""])[:3]
        rows.append(
            {
                "name": name,
                "role": role or "included",
                "amount_text": amount or None,
                "evidence_id": evidence(
                    name.capitalize() + " " + amount if image and amount else text
                ),
            }
        )
    value = {
        "schema_version": 1,
        "kind": "recipe" if ingredients else "note",
        "title": title,
        "summary": text,
        "topics": [topic],
        "composition": ("partial" if partial else "complete")
        if ingredients
        else "unknown",
        "ingredients": rows,
        "minutes": minutes,
        "minutes_evidence_id": evidence(f"{minutes} минут") if minutes else None,
        "steps": [{"text": step, "evidence_id": evidence(step)} for step in steps],
        "evidence": facts,
    }
    catalog.append((text if not data else None, data, value))


example(
    RECIPES,
    "Салат без майонеза",
    "Салат без майонеза. Состав — кукуруза, яйцо, йогурт",
    ["кукуруза||150 г", "яйцо||1 шт.", "йогурт||2 ст. л.", "майонез|excluded"],
    "salad",
    15,
    steps=["Нарежьте яйцо.", "Перемешайте с кукурузой и йогуртом."],
)
example(
    OPS,
    "Ротация логов",
    "Настроил ротацию логов через logrotate. Хранить 7 дней, сжимать в gzip. Проверил на стейджинге — работает стабильно.",
)
example(
    DESIGN,
    "Типографика",
    "Базовая шкала 12 / 14 / 16 / 20 / 24 / 32. Использовать не более 3 начертаний. Контраст и ритм важнее разнообразия.",
)
example(
    RECIPES,
    "Салат с фасолью",
    "Вместо майонеза берём сметану. Салат из кукурузы и фасоли",
    ["фасоль", "кукуруза", "сметана", "майонез|excluded"],
    "beans",
    10,
    steps=["Смешать и заправить сметаной."],
)
example(
    DESIGN,
    "Книги о дизайне",
    "Типографика, модульные сетки и история книги.",
    image="books",
)
example(
    RECIPES,
    "Овсяная каша с бананом",
    "Овсяные хлопья 80 г, молоко 300 мл, банан 1 шт. Варить 7 минут.",
    ["овсяные хлопья||80 г", "молоко||300 мл", "банан||1 шт."],
    minutes=7,
    steps=["Варить 7 минут."],
)
example(
    DESIGN,
    "Палитра гор",
    "Собрать палитру для обложки из оттенков пейзажа.",
    image="hills",
)
example(
    OPS,
    "Шпаргалка по Git",
    "Полезные команды Git. git switch — переключить ветку, git stash — временно сохранить изменения, git rebase -i — интерактивный режим.",
)
example(
    RECIPES,
    "Салат с йогуртом",
    "Кукуруза, йогурт. Конец списка обрезан",
    ["кукуруза", "йогурт"],
    partial=True,
)
example(
    RECIPES,
    "Салат с заправкой",
    "Кукуруза и две ложки майонеза",
    ["кукуруза", "майонез||две ложки"],
)
example(
    RECIPES,
    "Закуска из нута",
    "Вместо кукурузы берём нут",
    ["нут", "кукуруза|alternative"],
)
example(
    RECIPES,
    "Золотые блины",
    "Блины из кукурузной муки",
    ["кукурузная мука"],
    partial=True,
)
example(
    RECIPES,
    "Овощная добавка",
    "Если хочется, добавьте кукурузу",
    ["кукуруза|optional"],
    partial=True,
)
example(
    RECIPES,
    "Тост с сыром",
    "Хлеб, сыр, помидор. Запекать 5 минут.",
    ["хлеб", "сыр", "помидор"],
    minutes=5,
    steps=["Запекать 5 минут."],
)
example(
    RECIPES,
    "Творог с ягодами",
    "Творог и черника. Вместо черники подойдёт клубника.",
    ["творог", "черника", "клубника|alternative"],
)
for title, text in [
    (
        "Контейнеры",
        "Собирать приложение и запускать его в разных стадиях Dockerfile. В финальном образе оставить только необходимые файлы.",
    ),
    (
        "Миграции",
        "Перед развёртыванием проверить обновление на копии пустой базы и на тестовом наборе данных.",
    ),
    (
        "Мониторинг",
        "Измерять время ответа по перцентилям. Отдельно следить за ошибками записи и временем ожидания в очереди.",
    ),
    (
        "Резервная копия",
        "Снимок базы и каталог файлов восстанавливать вместе. Проверить чтение случайного вложения.",
    ),
    (
        "Стенд для проверки",
        "Завести отдельное пространство имён для каждого прогона и освобождать его после тестов.",
    ),
    (
        "Очередь задач",
        "Воркер берёт короткую аренду и продлевает её до завершения работы. Просроченное задание вернётся в очередь.",
    ),
    (
        "Состояние сервиса",
        "Проверка готовности включает соединение с базой. Вызывать внешнюю модель при этом не нужно.",
    ),
    (
        "Индексы PostgreSQL",
        "Сравнить планы полнотекстового запроса до и после добавления индекса GIN.",
    ),
]:
    example(OPS, title, text)
for title, text in [
    (
        "Модульная сетка",
        "Четыре колонки на большом экране. На узком сохраняем порядок чтения и увеличиваем область касания.",
    ),
    (
        "Цветовые пары",
        "Проверять контраст текста с фоном и в обычном состоянии, и при наведении.",
    ),
    (
        "Полевые заметки",
        "Попросить человека найти вчерашнюю запись. Считать попытки и время до открытия.",
    ),
    (
        "Тихая анимация",
        "Прерывать переход к группе при жесте. Для режима сокращённого движения сразу показывать результат.",
    ),
    (
        "Длинные названия",
        "Оставить две строки для заголовка в превью и раскрывать его целиком в режиме чтения.",
    ),
    (
        "Иконки для навигации",
        "Выбрать единый вес линий. Подписывать действия с неоднозначными символами.",
    ),
    (
        "Пустое состояние",
        "Показывать поле ввода и одно понятное действие. Пример открывать отдельно.",
    ),
]:
    example(DESIGN, title, text)
assert len(catalog) == 30


class Fixture:
    def extract(self, source, schema, cancellation):
        for text, data, record in catalog:
            if source == ({"image-1": digest(data)} if data else {"text-1": text}):
                return ExtractionV1.model_validate(record)
            # Текстовые варианты контрольных снимков не содержат количеств и времени.
            if (
                data
                and record["kind"] == "recipe"
                and source == {"text-1": record["summary"]}
            ):
                return ExtractionV1.model_validate(
                    {
                        **record,
                        "minutes": None,
                        "minutes_evidence_id": None,
                        "ingredients": [
                            {**i, "amount_text": None, "evidence_id": "e1"}
                            for i in record["ingredients"]
                        ],
                        "steps": [],
                        "evidence": [
                            {
                                "id": "e1",
                                "source_id": "text-1",
                                "text": record["summary"],
                            }
                        ],
                    }
                )
        raise ValueError("unknown")


class Manual:
    def extract(self, source, schema, cancellation):
        # Текст сохраняется как цитата. Для снимков ждём заполнения полей владельцем.
        text = source.get("text-1")
        if not text:
            return None
        return ExtractionV1.model_validate(
            {
                "schema_version": 1,
                "kind": "note",
                "title": text.strip().splitlines()[0][:120],
                "summary": None,
                "topics": [],
                "composition": "unknown",
                "ingredients": [],
                "steps": [],
                "minutes": None,
                "minutes_evidence_id": None,
                "evidence": [
                    {
                        "id": "manual-text",
                        "source_id": "text-1",
                        "text": text.strip()[:500],
                    }
                ],
            }
        ).verify(source)
