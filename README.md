# ДЗ1 по MLOps. Сервис распознавания цифр

[![GitHub Actions](https://github.com/alexey077/mlops_hw1/actions/workflows/ci.yml/badge.svg)](https://github.com/alexey077/mlops_hw1/actions/workflows/ci.yml)

Проект запускает готовую модель [MNIST-12 с Hugging Face](https://huggingface.co/onnxmodelzoo/mnist-12) и принимает запросы по [Open Inference Protocol V2](https://github.com/kserve/open-inference-protocol/blob/main/specification/protocol/inference_rest.md) через REST. Один запрос содержит одно чёрно-белое изображение размером 28 × 28. Модель возвращает 10 оценок классов от 0 до 9. Индекс наибольшей оценки — предсказанная цифра.

## Запуск опубликованного образа

| Параметр | Значение |
| --- | --- |
| Реестр | [GHCR](https://github.com/alexey077/mlops_hw1/pkgs/container/mlops_hw1) |
| Образ для сдачи | `ghcr.io/alexey077/mlops_hw1@sha256:1368aa17ceceffbfee88d0fc55b45f53bca31e1c3c07de3123be41ddeecad48b` |
| Последняя успешная сборка | `ghcr.io/alexey077/mlops_hw1:latest` |
| Размер для `linux/amd64` в реестре | 85,7 МБ |
| Размер с SBOM и данными сборки | 88,3 МБ |
| Платформа | `linux/amd64` |
| Порт в контейнере | `8000` |
| Имя и версия модели | `mnist`, `1` |
| Метаданные для автопроверки | `GET /v2/models/mnist` |

Образ для сдачи доступен из публичного GHCR. Для скачивания учётная запись не нужна.

```bash
model_image=ghcr.io/alexey077/mlops_hw1@sha256:1368aa17ceceffbfee88d0fc55b45f53bca31e1c3c07de3123be41ddeecad48b
docker pull --platform linux/amd64 "$model_image"
docker run --rm --platform linux/amd64 --name mnist \
  --cpus=4 --memory=16g -p 8000:8000 "$model_image"
```

Модель входит в образ и загружается при старте. Для предсказаний контейнеру достаточно CPU. Образ собран из ревизии `ee0f958`. Сборка, тесты и публикация прошли в [GitHub Actions #4](https://github.com/alexey077/mlops_hw1/actions/runs/50855868045).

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

Адреса модели также доступны в варианте `/v2/models/mnist/versions/1` с нужным суффиксом. Некорректное тело возвращает HTTP 400 и JSON вида `{"error": "..."}`. Неизвестная модель или версия возвращает HTTP 404. Проверки покрывают маршруты и сигнатуры, 30 размеченных изображений всех 10 классов, 82 сгенерированных тензора, параллельные запросы, оба способа передачи пикселей и ошибки формата. [Тесты HTTP-контракта](tests/test_contract.py).

## Сборка и CI/CD

```bash
sha256sum --check models/SHA256SUMS
docker build --platform linux/amd64 -t mlops-hw1:local .
bash scripts/check_image.sh mlops-hw1:local
```

Скрипт запускает контейнер `mnist` на порту 8000 с лимитами 4 CPU и 16 ГиБ памяти, ждёт готовности и проверяет REST-контракт. Контейнер остаётся запущенным для повторной проверки и замеров. После завершения его можно остановить командой `docker rm -f mnist`.

Модель входит в образ. Базовый Python-образ закреплён по дайджесту, версии Python-пакетов закреплены в [requirements.txt](requirements.txt). FastAPI и Uvicorn обслуживают HTTP, а `onnx.reference.ReferenceEvaluator` исполняет ONNX-граф на CPU. Процесс запускается от непривилегированного пользователя. При старте каждый worker загружает модель и пробует вычислить оценки на нулевом входе.

GitHub Actions проверяет SHA-256 весов, собирает образ для `linux/amd64` и тестирует его под лимитами задания. Для `main` пайплайн публикует тег ревизии с SBOM и сопоставляет размер сжатых слоёв и конфигурации с лимитом 1 ГБ. Затем пайплайн скачивает образ без учётных данных, запускает его по дайджесту и повторяет тесты. После успешного нагрузочного прогона `latest` начинает ссылаться на тот же дайджест. [Сценарий GitHub Actions](.github/workflows/ci.yml).

## Нагрузочное тестирование

Все **54 898 запросов** в 12 прогонах прошли без HTTP-ошибок и ошибок проверки ответа. При 50 виртуальных пользователях медиана пропускной способности составила **468,48 запроса/с**, медиана p95 — **182,09 мс**.

k6 по кругу отправлял сервису 30 снимков из тестовой части MNIST. После 5 секунд прогрева запускались 1, 5, 20 и 50 виртуальных пользователей, по три прогона по 20 секунд. Отчёт содержит throughput, p50/p95/p99, разброс по повторам, количество ошибок и пики CPU и памяти. [Отчёт с результатами](benchmark/report.md) · [Замеры GitHub Actions](https://github.com/alexey077/mlops_hw1/actions/runs/50855868045).

Чтобы повторить весь замер в Linux с Docker, запустите контейнер через `scripts/check_image.sh`, затем выполните команды в папке репозитория.

```bash
results_dir=$(mktemp -d)
bash benchmark/run.sh "$results_dir"
python3 benchmark/render_report.py "$results_dir" \
  --revision "$(git rev-parse HEAD)" --image mlops-hw1:local \
  --environment "Укажите ОС, модель CPU и объём памяти" \
  --output "$results_dir/report.md"
```

## Проверка качества модели

На полной тестовой части MNIST модель правильно определила **9 890 из 10 000** цифр. Точность top‑1 составила **98,90%**. При проверке использовались веса из образа и тот же `DigitModel`, что обслуживает HTTP-запросы. Для каждого изображения пиксели делились на 255, предсказанием считался индекс максимальной оценки.

<details>
<summary>Как воспроизвести оценку</summary>

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python - <<'PY'
from gzip import decompress
from urllib.request import urlopen

import numpy as np
from service import DigitModel

source = "https://ossci-datasets.s3.amazonaws.com/mnist"

def read_dataset_file(filename, header_size):
    with urlopen(f"{source}/{filename}", timeout=30) as response:
        return np.frombuffer(decompress(response.read()), dtype=np.uint8, offset=header_size)

model = DigitModel.load()
images = read_dataset_file("t10k-images-idx3-ubyte.gz", 16).reshape(-1, *model.input.shape)
labels = read_dataset_file("t10k-labels-idx1-ubyte.gz", 8)
correct = sum(
    model.predict(image.astype(np.float32) / 255).argmax() == label
    for image, label in zip(images, labels, strict=True)
)
print(f"{correct}/{len(labels)} ({correct / len(labels):.2%})")
PY
```

</details>

## Соответствие заданию

| Требование | Где проверить |
| --- | --- |
| Готовая модель с Hugging Face | [Ревизия MNIST-12](https://huggingface.co/onnxmodelzoo/mnist-12/tree/1cd752f4a3d818fa215aa621c78b8a10a4a1a3a5) · [SHA-256 файла](models/SHA256SUMS) |
| Open Inference Protocol V2 | [Запросы, сигнатуры и ошибки](#проверка-сервиса) · [Тесты](tests/test_contract.py) |
| Docker и лимиты 4 CPU и 16 ГиБ | [Dockerfile](Dockerfile) · [Скрипт проверки лимитов](scripts/check_image.sh) |
| CI/CD и публичный OCI-реестр, размер до 1 ГБ | [Запуск сборки и публикации](https://github.com/alexey077/mlops_hw1/actions/runs/50855868045) · [Запуск образа по дайджесту](#запуск-опубликованного-образа) |
| Дополнительный балл за нагрузочный отчёт | [Методика и результаты](benchmark/report.md) |

## Источники данных

- Веса MNIST-12 распространяются по Apache 2.0. Файл весов в репозитории проверен по SHA-256 оригинала с Hugging Face. [Модель](https://huggingface.co/onnxmodelzoo/mnist-12) · [Лицензия модели](models/LICENSE).
- Тесты берут первые три изображения каждой цифры в исходном порядке тестовой части MNIST. У записи есть исходный индекс, метка и 28 строк пикселей. Пиксели делятся на 255 при формировании запроса. [Размеченные примеры](examples/mnist-test-samples.json) · [Описание MNIST](https://huggingface.co/datasets/ylecun/mnist).
