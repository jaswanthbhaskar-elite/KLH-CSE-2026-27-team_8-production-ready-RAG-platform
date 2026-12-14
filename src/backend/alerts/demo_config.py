"""
LOCAL DEMO CONFIGURATION ONLY. Nothing in authentication, authorization or the alerts business logic reads this file: it is used by
`tools/link_demo_student.py` (and its tests) to prepare a local demonstration database.

The designated demo student account is linked to exactly one synthetic record, the one with 71% attendance (below the default 75% threshold).
Override with the DEMO_STUDENT_EMAIL / DEMO_STUDENT_RECORD environment variables or the script's arguments.
"""

import os

DEMO_STUDENT_EMAIL = os.environ.get("DEMO_STUDENT_EMAIL", "jaswanthbhaskar@klh.edu.in")
DEMO_STUDENT_RECORD = os.environ.get("DEMO_STUDENT_RECORD", "KLH-DEMO-008")        # Jaswanth Bhaskar (synthetic; shipped as Meera Joshi), 71% attendance
