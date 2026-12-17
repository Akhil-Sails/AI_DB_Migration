import asyncio
import os
import sys

# Add backend dir to python path
sys.path.append(r"d:\Spec Driven Development\AgenticAI_DBMigration\agenticdbmigrator\backend")

from app.services.regression_pipeline import generate_regression_test_async
from app.models.db import ErrorRecord
from unittest.mock import MagicMock

async def main():
    mock_error = ErrorRecord()
    mock_error.id = "12345"
    mock_error.technical_details = """TypeError: unsupported operand type(s) for +: 'int' and 'str'

Traceback (most recent call last):
  File "d:\\Spec Driven Development\\AgenticAI_DBMigration\\agenticdbmigrator\\backend\\app\\services\\migration_engine.py", line 42, in _migrate_table_dispatch
    batch_size = table_plan.batch_size + "500"
TypeError: unsupported operand type(s) for +: 'int' and 'str'
"""
    await generate_regression_test_async(mock_error)
    print("Done")

if __name__ == "__main__":
    asyncio.run(main())
