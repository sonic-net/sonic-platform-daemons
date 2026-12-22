import os
import sys
from unittest.mock import MagicMock

tests_path = os.path.dirname(os.path.abspath(__file__))
modules_path = os.path.dirname(tests_path)
sys.path.insert(0, modules_path)

os.environ["PROVISIOND_UNIT_TESTING"] = "1"

from sonic_py_common import daemon_base  # noqa: E402
daemon_base.db_connect = MagicMock()
