# Step 1: build the web pages. Node is needed only here, not in the final image.
FROM node:24-slim AS pages
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

# Step 2: the app itself.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY backend backend
COPY sample_data sample_data
COPY --from=pages /frontend/dist frontend/dist
# If someone breaks into the app, they don't become the container's administrator.
RUN useradd --no-create-home app
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "app.site:make_site", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
