FROM python:3.10-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    pciutils \
    && rm -rf /var/lib/apt/lists/*

# Copy automation scripts
COPY trex_smoke_test.py .
COPY trex_exporter.py .
COPY run_multinode_test.sh .

# Expose Prometheus Exporter Port
EXPOSE 8000

# Default command runs the exporter
CMD ["python3", "trex_exporter.py"]
