FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py report.py stats.py index.html ./
RUN mkdir reports && chown nobody reports
USER nobody
CMD ["python", "-B", "app.py"]
