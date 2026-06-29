FROM python:3.11-slim

# Install system dependencies (poppler for PDF, libreoffice for PPTX)
RUN apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    libreoffice-impress \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files
COPY backend/ ./backend/
COPY .env .env

# Create uploads directory
RUN mkdir -p uploads

# Expose port
EXPOSE 5000

# Run the app
WORKDIR /app/backend
CMD ["python", "app.py"]
