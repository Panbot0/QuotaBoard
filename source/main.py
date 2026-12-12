"""源码入口；根目录 main.py 是便携运行入口。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from app.main import main

if __name__ == "__main__":
    main()
