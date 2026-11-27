FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
# api-gateway pulls in sentence-transformers -> torch for query
# embedding. Same CPU-only fix as docling-service: --extra-index-url
# lets pip pick the CPU wheel in the same resolution pass, instead of
# defaulting to the CUDA build this box never uses.
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu

COPY app ./app

CMD ["python", "-u", "app/main.py"]
