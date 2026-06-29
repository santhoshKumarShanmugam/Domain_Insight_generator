
import os
from dotenv import load_dotenv

load_dotenv()

# HuggingFace API Key (loaded from .env file)
HF_API_KEY = os.getenv("HF_API_KEY")

# Public base URL of THIS Flask app (no trailing slash).
# Teams members will open quiz links from this address, so it must be reachable from their machines.
# Examples:
#   - LAN:   "http://192.168.1.50:5000"
#   - ngrok: "https://abcd-1234.ngrok-free.app"
#   - AWS:   "http://your-ec2-public-ip:5000"
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:5000")
