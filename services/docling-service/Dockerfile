FROM python:3.11-slim

# Docling's dependencies (torch, opencv, etc.) need build tooling on
# Linux images too, not just Windows. This mirrors the Microsoft
# C++ Build Tools requirement on Windows.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
# docling pulls in torch as a dependency, and PyPI's default torch
# wheel bundles several GB of NVIDIA CUDA libraries this box never
# uses (we run OCR on CPU only). Installing the CPU-only build from
# PyTorch's own index first means pip never touches those huge CUDA
# packages at all when it resolves the rest of requirements.txt.
# Single combined install: docling pulls in torch, and PyPI's default
# torch wheel for Linux bundles several GB of NVIDIA CUDA packages
# this box never uses (OCR runs on CPU only). --extra-index-url adds
# PyTorch's CPU-only wheels as candidates IN THE SAME resolution pass,
# so pip picks the CPU build instead of fetching CUDA torch fresh a
# moment later, which is what happened when this was two separate
# RUN commands.
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu
COPY app ./app

# Shared volume where api-gateway drops raw uploaded files
VOLUME ["/data/uploads"]

CMD ["python", "-u", "app/main.py"]
