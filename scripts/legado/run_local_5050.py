"""Sobe o Onix localmente numa porta separada (5050), já que a 5000
está ocupada pelo container Docker do ZayaWeb neste PC. Uso:
    python run_local_5050.py
"""
import os

os.environ.setdefault("DEBUG", "False")

from OnixWeb.config import config_dict
from OnixWeb import create_app

app_config = config_dict["Production"]
app = create_app(app_config)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5050, debug=False)
