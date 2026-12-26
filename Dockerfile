FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY kyabola ./kyabola
RUN useradd --create-home app && mkdir data && chown app data
USER app
CMD ["uvicorn", "kyabola.app:app", "--host", "127.0.0.1", "--port", "8000"]
