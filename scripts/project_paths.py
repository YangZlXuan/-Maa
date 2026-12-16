"""按脚本位置定位文件，避免启动目录影响资源读取和日志存放。"""

from pathlib import Path


SCRIPTS = Path(__file__).resolve().parent
WEB = SCRIPTS / "web"
RESOURCE = SCRIPTS.parent / "resource"
LOGS = SCRIPTS.parent / "logs"
ERROR_SCREENSHOTS = SCRIPTS.parent / "log" / "error"
