# stacksense/analytics/__init__.py
"""Analytics and insights"""

from stacksense.analytics.analyzer import Analytics
from stacksense.analytics.anomaly import detect_anomalies

__all__ = ["Analytics", "detect_anomalies"]
