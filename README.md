
# PDF Vision Insights Project

## Features
- Upload PDF slides
- Converts each page to image
- Uses HuggingFace Vision-Language Model
- Explains slides for non-experts

## Setup
```bash
pip install python-dotenv
pip install flask pdf2image pillow requests
pip install python-pptx
pip install poppler
python backend/app.py
install pywin32
winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
choco install ffmpeg -y
```

Add HuggingFace API key in backend/config.py
