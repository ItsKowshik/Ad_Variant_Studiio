FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY adstudio ./adstudio
ENV ADSTUDIO_DB=/data/usage.db ADSTUDIO_OUT=/data/output
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "adstudio.api:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000"]
