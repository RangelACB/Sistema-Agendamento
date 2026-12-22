FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_HOST=0.0.0.0 \
    FLASK_PORT=5000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --system agenda && useradd --system --gid agenda --home-dir /app agenda
COPY --chown=agenda:agenda agenda ./agenda
RUN mkdir -p /data/sessions /data/reports /app/instance/sessions \
    && chown -R agenda:agenda /data /app/instance

USER agenda

EXPOSE 5000

CMD ["python", "-u", "agenda/app.py"]
