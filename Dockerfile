FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gpuview gpuview
COPY sim/fake_dcgm.py sim/fake_dcgm.py
ENV PYTHONDONTWRITEBYTECODE=1
USER 65532
ENTRYPOINT ["python"]
CMD ["-m", "gpuview", "serve"]
