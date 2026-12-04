FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir telethon==1.40.0
COPY tg.py vk.py bot.py ./
ENV PYTHONUNBUFFERED=1
CMD ["python", "tg.py", "listen"]
