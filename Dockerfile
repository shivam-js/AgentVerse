FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && if [ "$(uname -m)" = "x86_64" ]; then \
         pip install --no-cache-dir torch==2.6.0+cpu --index-url https://download.pytorch.org/whl/cpu; \
       else \
         pip install --no-cache-dir "torch>=2.6,<2.7"; \
       fi \
    && pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
