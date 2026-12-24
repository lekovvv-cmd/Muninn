FROM node:22-alpine AS ui
WORKDIR /ui
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN ./node_modules/.bin/vite build

FROM python:3.13-slim AS api
WORKDIR /app
COPY server/requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock && mkdir /data && chown 10001 /data
COPY server/vectors.lock .
RUN pip install --no-deps --no-cache-dir -r vectors.lock
COPY server/database.lock .
RUN pip install --no-cache-dir -r database.lock
COPY server/media.lock .
RUN pip install --no-deps --no-cache-dir -r media.lock
COPY server/speech.lock .
RUN pip install --no-deps --no-cache-dir -r speech.lock
COPY server/ ./
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python","serve.py"]

FROM api
COPY --from=ui /ui/dist /app/dist
