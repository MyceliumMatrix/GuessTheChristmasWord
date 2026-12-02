FROM python:3.11-slim

# Set environment variables for better performance and security
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install dependencies and Gunicorn
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir gunicorn flask-cors

# Copy application files (keep templates/ in its own directory)
COPY app.py .
COPY data/ ./data/
COPY templates/ ./templates/

# Create a non-root user on Debian-based python:3.11-slim
RUN addgroup --gid 1000 appgroup && \
    adduser --uid 1000 --gid 1000 --shell /usr/sbin/nologin --disabled-password --gecos "" appuser

# Ensure score persistence works for the non-root user
RUN chown -R appuser:appgroup /app

USER appuser

EXPOSE 5000

# Bind to 0.0.0.0 inside the container so mapped ports/tunnels can reach Gunicorn
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "app:app"]
