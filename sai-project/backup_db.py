"""Backup and restore the SQLite database.

Usage:
    python backup_db.py                   # make a backup in backups/
    python backup_db.py restore <file>    # restore from a backup file
"""

import os
import shutil
import sqlite3
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'instance', 'intellitrack.db')
BACKUP_DIR = os.path.join(BASE_DIR, 'backups')


def backup(db_path=DB_PATH, backup_dir=BACKUP_DIR):
    """Copy the database safely (works even while the app is running)."""
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    target = os.path.join(backup_dir, f'intellitrack_{stamp}.db')
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return target


def restore(backup_file, db_path=DB_PATH):
    """Replace the database with a backup. The old file is kept as .before_restore."""
    if not os.path.exists(backup_file):
        raise FileNotFoundError(backup_file)
    if os.path.exists(db_path):
        shutil.copy2(db_path, db_path + '.before_restore')
    shutil.copy2(backup_file, db_path)
    return db_path


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'restore':
        print('Restored:', restore(sys.argv[2]))
    else:
        print('Backup created:', backup())
