FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# 스케줄러가 KST 기준으로 명시적으로 동작하지만, 컨테이너 자체도 KST로 맞춰둔다.
ENV TZ=Asia/Seoul

CMD ["python", "-m", "app.main"]
