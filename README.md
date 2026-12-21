# ДЗ1 по MLOps. Сервис распознавания цифр

[![GitHub Actions](https://github.com/alexey077/mlops_hw1/actions/workflows/ci.yml/badge.svg)](https://github.com/alexey077/mlops_hw1/actions/workflows/ci.yml)

Проект запускает готовую модель [MNIST-12 с Hugging Face](https://huggingface.co/onnxmodelzoo/mnist-12) и принимает запросы по [Open Inference Protocol V2](https://github.com/kserve/open-inference-protocol/blob/main/specification/protocol/inference_rest.md) через REST. Один запрос содержит одно чёрно-белое изображение размером 28 × 28. Модель возвращает 10 оценок классов от 0 до 9. Индекс наибольшей оценки — предсказанная цифра.

## Запуск опубликованного образа

| Параметр | Значение |
| --- | --- |
| Реестр | [GHCR](https://github.com/alexey077/mlops_hw1/pkgs/container/mlops_hw1) |
| Образ для сдачи | `ghcr.io/alexey077/mlops_hw1@sha256:89ce9d25788d17cc4df452ad858731968f4c6483d5cab7236db764d772c39460` |
| Последняя успешная сборка | `ghcr.io/alexey077/mlops_hw1:latest` |
| Размер для `linux/amd64` в реестре | 85,7 МБ |
| Платформа | `linux/amd64` |
| Порт в контейнере | `8000` |
| Имя и версия модели | `mnist`, `1` |
| Метаданные для автопроверки | `GET /v2/models/mnist` |

Образ для сдачи доступен из публичного GHCR. Для скачивания учётная запись не нужна.

```bash
model_image=ghcr.io/alexey077/mlops_hw1@sha256:89ce9d25788d17cc4df452ad858731968f4c6483d5cab7236db764d772c39460
docker pull --platform linux/amd64 "$model_image"
docker run --rm --platform linux/amd64 --name mnist \
  --cpus=4 --memory=16g -p 8000:8000 "$model_image"
```

Модель входит в образ и загружается при старте. Для предсказаний контейнеру достаточно CPU. Образ собран из ревизии `8a48f7e`. Сборка, тесты и публикация прошли в [GitHub Actions #2](https://github.com/alexey077/mlops_hw1/actions/runs/50851345702).

## Проверка сервиса

Клонируйте репозиторий, откройте второй терминал в папке проекта и выполните команды при запущенном контейнере.

```bash
curl -fsS --retry 25 --retry-all-errors --retry-delay 1 http://127.0.0.1:8000/v2/health/ready
curl -fsS http://127.0.0.1:8000/v2/models/mnist
curl -fsS -H 'Content-Type: application/json' \
  --data-binary @examples/digit-7.json \
  http://127.0.0.1:8000/v2/models/mnist/infer
python3 tests/test_contract.py
```

Файл `examples/digit-7.json` содержит готовый запрос с изображением цифры **7**. Сервис возвращает 10 оценок, максимум ожидается по индексу 7. Это оценки до Softmax. Для реальных изображений используется чёрный фон и светлая цифра, значения пикселей масштабируются до диапазона от 0 до 1. JSON принимает как плоский массив из 784 чисел, так и вложенный массив той же формы.

| Направление | Имя тензора | Тип | Форма |
| --- | --- | --- | --- |
| Вход | `Input3` | `FP32` | `[1, 1, 28, 28]` |
| Выход | `Plus214_Output_0` | `FP32` | `[1, 10]` |

| Метод | Адрес | Назначение |
| --- | --- | --- |
| GET | `/v2` | Метаданные сервера |
| GET | `/v2/health/live` | Проверка доступности процесса |
| GET | `/v2/health/ready` | Проверка готовности к запросам |
| GET | `/v2/models/mnist` | Сигнатура входа и выхода |
| GET | `/v2/models/mnist/ready` | Проверка готовности модели |
| POST | `/v2/models/mnist/infer` | Вычисление предсказания |

Адреса модели также доступны в варианте `/v2/models/mnist/versions/1` с нужным суффиксом. Некорректное тело возвращает HTTP 400 и JSON вида `{"error": "..."}`. Неизвестная модель или версия возвращает HTTP 404. Тесты проверяют маршруты, классификацию цифры, конкурентные запросы, случайные входы на основе метаданных и ошибки формата.

## Сборка и CI/CD

```bash
docker build --platform linux/amd64 -t mlops-hw1:local .
docker run --rm --platform linux/amd64 --cpus=4 --memory=16g \
  -p 8000:8000 mlops-hw1:local
```

При изменениях в коде GitHub Actions собирает образ, запускает его с лимитами 4 CPU и 16 ГиБ памяти и выполняет тесты. При успешной проверке ревизии в `main` workflow также гоняет нагрузку и публикует образ в GHCR с тегами `latest` и `sha-<commit>`. Публикация включает SBOM. Workflow проверяет, что размер сжатых слоёв образа `linux/amd64` в реестре меньше 1 ГБ.

Прямые зависимости сервиса — FastAPI, Uvicorn и ONNX. [Список версий](requirements.txt) также закрепляет транзитивные зависимости, включая NumPy, который нужен для тензоров и входит в зависимости ONNX. Модель исполняется встроенным `onnx.reference.ReferenceEvaluator`. Тест HTTP-контракта использует стандартную библиотеку Python, генератор нагрузки запускается отдельно от сервиса.

## Нагрузочное тестирование

При 20 виртуальных пользователях сервис обработал 329,68 запроса в секунду при p95 90,86 мс. Все 9 089 запросов в трёх измерениях прошли без ошибок. [Отчёт о нагрузочном тестировании](benchmark/report.md) · [Исходные метрики в GitHub Actions](https://github.com/alexey077/mlops_hw1/actions/runs/50851345702/artifacts/17459847574).

Для локального прогона нужен k6 1.6.0 и запущенный сервис.

```bash
mkdir -p benchmark/results
VUS=1 DURATION=5s k6 run --quiet benchmark/load.js
for vus in 1 5 20; do
  VUS="$vus" DURATION=20s RESULT_PATH="benchmark/results/vus-$vus.json" \
    k6 run --quiet benchmark/load.js
done
python3 benchmark/render_report.py benchmark/results \
  --revision "$(git rev-parse HEAD)" \
  --environment "Укажите ОС, число CPU, объём памяти и способ запуска сервиса"
```

## Источники данных

- Модель [onnxmodelzoo/mnist-12](https://huggingface.co/onnxmodelzoo/mnist-12/tree/1cd752f4a3d818fa215aa621c78b8a10a4a1a3a5), ревизия `1cd752f4a3d818fa215aa621c78b8a10a4a1a3a5`. Весовой файл совпадает с копией [ONNX Model Zoo](https://github.com/onnx/models/blob/main/validated/vision/classification/mnist/model/mnist-12.onnx) по SHA-256 `5c688690f8bacf667d4c2074af5ad0646ca328d7ab03eccf944a65b320171bdd`. [Лицензия модели Apache 2.0](models/LICENSE).
- Пример запроса использует первый снимок из тестовой части [MNIST](https://yann.lecun.com/exdb/mnist/) Яна Лекуна, Коринны Кортес и Кристофера Бёрджеса. Пиксели преобразованы в числа от 0 до 1.
