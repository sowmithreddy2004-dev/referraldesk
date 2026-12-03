FROM python:3.12-slim
WORKDIR /app
COPY transcriber/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Download the Whisper model at build time so the running service needs no internet access.
ENV WHISPER_MODEL=base.en WHISPER_DIR=/models
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8', download_root='/models')"
COPY transcriber/app.py .
EXPOSE 9100
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9100"]
