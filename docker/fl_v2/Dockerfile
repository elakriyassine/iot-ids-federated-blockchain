# Image du runtime v2 (agents et agregateur) : dependances seulement.
# Le code (src_fl, docker/agent, docker/aggregator/aggregator.py, docker/fl_v2) est monte en lecture seule par
# docker-compose-fix3.yml : les conteneurs executent exactement le code de l'hote et de la simulation.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app:/app/docker
WORKDIR /app
COPY requirements-fix3.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-fix3.txt
CMD ["python", "-B", "-m", "fl_v2.agent"]
