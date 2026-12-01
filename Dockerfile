FROM python:3.11-slim

# Set environment variables for better performance and security
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install necessary dependencies (gunicorn)
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    pip install gunicorn flask_cors

# Copy application files
COPY app.py templates/ scores.json .
# If scores.json doesn't exist yet, create it here to avoid empty container errors
#RUN touch scores.json

# Expose the port Gunicorn will listen on (Internal)
EXPOSE 5000

# Set up permissions for non-root user if needed (optional but good practice)
RUN addgroup -g 1000 -S appgroup && \
    adduser -u 1000 -s /bin/false -G appgroup appuser

# Change ownership to ensure score persistence works correctly
RUN chown -R appuser:appgroup /app

USER appuser

# Run the app with Gunicorn (Binding to 127.0.0.1 for tunnel security)
CMD ["gunicorn", "--bind", "127.0.0.1:5000", "--workers", "4", "app:app"]
