FROM python:3.12-slim

WORKDIR /app

# 先拷贝依赖清单以充分利用 Docker 构建缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 拷贝应用代码与知识库文档
COPY app ./app
COPY evals ./evals
COPY tests ./tests
COPY kb_docs ./kb_docs

# 运行时数据目录（建议通过 volume 挂载持久化）
RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
