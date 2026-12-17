FROM python:3.12-slim

WORKDIR /bridge

RUN pip install --no-cache-dir pyserial

COPY bridge.py .

ENTRYPOINT ["python", "bridge.py"]
