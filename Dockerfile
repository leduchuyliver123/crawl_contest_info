FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY core ./core
COPY crawler ./crawler
COPY api ./api

EXPOSE 8000
# PORT do dịch vụ hosting đặt (nếu có); --proxy-headers để lấy đúng IP người dùng sau proxy HTTPS
CMD ["sh", "-c", "uvicorn api.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
