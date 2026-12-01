"""启动入口（从项目根目录运行）。"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from app.main import main

if __name__ == "__main__":
    main()
