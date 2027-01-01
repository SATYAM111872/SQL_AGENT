FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements.lock pyproject.toml ./
COPY src src
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-deps .
COPY configs configs
COPY tests/fixtures tests/fixtures
RUN useradd -m runner && mkdir runs data && chown runner runs data
USER runner
ENTRYPOINT ["sql-agent"]
CMD ["demo"]
