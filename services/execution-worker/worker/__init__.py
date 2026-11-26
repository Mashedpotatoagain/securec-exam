"""SecureC Exam execution worker.

Compiles and runs untrusted C programs inside a sandbox. The worker holds one
credential, the worker token, and talks only to the backend's internal API.
"""

__version__ = "0.1.0"
