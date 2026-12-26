"""
Celery configuration for Lett'uce Eat project.
Gracefully handles environments where Celery is not installed.
"""

import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

try:
    from celery import Celery
    app = Celery('lettuce_eat')
    app.config_from_object('django.conf:settings', namespace='CELERY')
    app.autodiscover_tasks()
except ImportError:
    app = None
