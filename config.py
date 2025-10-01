import os
from dotenv import load_dotenv

# Load environment variables from .env if present
load_dotenv()

SUPPORTED_INSTRUMENTS = {
    'EUR/USD': {'type': 'forex', 'name': 'Euro vs US Dollar'},
    'DOWJONES': {'type': 'index', 'name': 'Dow Jones Industrial Average'},
    'NASDAQ': {'type': 'index', 'name': 'NASDAQ Composite'},
    'US50': {'type': 'index', 'name': 'US 50 Index (S&P 500)'}
}

ANALYSIS_CONFIG = {
    'update_interval_minutes': 5
}

# Email / Notifications configuration
EMAIL_CONFIG = {
    'smtp_host': os.getenv('SMTP_HOST', ''),
    'smtp_port': int(os.getenv('SMTP_PORT', '587')),
    'smtp_username': os.getenv('SMTP_USERNAME', ''),
    'smtp_password': os.getenv('SMTP_PASSWORD', ''),
    'from_address': os.getenv('EMAIL_FROM', ''),
    'to_addresses': ([addr for addr in os.getenv('EMAIL_TO', '').split(',') if addr] or ['lkaisa2147@gmail.com']),
    'use_tls': os.getenv('SMTP_USE_TLS', 'true').lower() == 'true'
}
