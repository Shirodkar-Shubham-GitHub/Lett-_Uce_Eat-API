#!/usr/bin/env python
"""
Lett'uce Eat Maintenance Script
Executes periodic maintenance routines:
- Expiring stale Split Bill sessions
- Releasing timed-out table reservations
- Clearing unclaimed contribution holds
- Finalizing stuck fully paid orders
- Retrying failed refund operations
"""

import os
import sys
from pathlib import Path

# Setup paths and environment
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django
django.setup()

from apps.split_bill.tasks import run_all_split_bill_maintenance_tasks


def main():
    print("Starting Lett'uce Eat backend maintenance routine...")
    results = run_all_split_bill_maintenance_tasks()
    print("Maintenance run completed successfully:")
    for task_name, count in results.items():
        print(f"  - {task_name}: {count}")


if __name__ == '__main__':
    main()
