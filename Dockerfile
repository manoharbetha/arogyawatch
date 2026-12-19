FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AROGYA_ENV=production
WORKDIR /app
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock && python -m pip check
COPY weather.py auth.py database.py health_api.py health_graph.py reports.py guntur_data.py indicators.py demo.html ./
COPY assets/ ./assets/
COPY data/region.json ./data/region.json
USER 10001:10001
EXPOSE 8073
HEALTHCHECK --interval=30s --timeout=12s --start-period=15s --retries=3 CMD ["python", "-c", "import os,urllib.request,urllib.parse as p; req=urllib.request.Request('http://127.0.0.1:8073/ready',headers={'Host':p.urlsplit(os.environ['AROGYA_ORIGIN']).netloc}); urllib.request.urlopen(req,timeout=10).close()"]
CMD ["python", "-m", "uvicorn", "weather:app", "--host", "0.0.0.0", "--port", "8073", "--limit-concurrency", "40", "--timeout-keep-alive", "5"]
