FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

# Generate the dashboard data file at build time so the dashboard command
# below shows the real sample data instead of synthetic demo mode.
# (.dockerignore keeps any local data/gold out of the build context; this
# file is created fresh inside the image.)
RUN python pipeline.py

EXPOSE 8501

# Default: run the pipeline end to end on the included sample data.
# Dashboard instead: docker run -p 8501:8501 <image> streamlit run app.py --server.address 0.0.0.0
# (gold data for the sample is generated at build time, so no demo mode)
CMD ["python", "pipeline.py"]
