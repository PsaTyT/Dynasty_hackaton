# conftest.py — chtoby pytest videl paket app iz kornya
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
