FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Download the PhysioNet 2012 data (open access) and unpack the records into the CSVs the app reads (a few minutes, once per build).
RUN if [ ! -f data/physionet2012/icustays.csv ]; then python -m ml.download_physionet2012 && python -m ml.convert_physionet2012; fi
EXPOSE 8000
CMD ["sh", "-c", "python -m app.seed_if_empty && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
