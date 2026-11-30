FROM python:3.11-slim

WORKDIR /app

# 당첨 확인 이미지에 한글을 그리기 위한 나눔 폰트 (slim 이미지에는 한글 폰트가 없다)
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-nanum \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# 스케줄러가 KST 기준으로 명시적으로 동작하지만, 컨테이너 자체도 KST로 맞춰둔다.
ENV TZ=Asia/Seoul

CMD ["python", "-m", "app.main"]
