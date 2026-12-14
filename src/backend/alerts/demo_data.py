"""
Ten FICTIONAL KLH students for demonstration. Every record is synthetic: invented names, `@demo.klh.example` addresses (a reserved
non-routable domain) and made-up numbers. They stand for no real person. Each one shows a different alert scenario.
"""

DEMO_LABEL = "Synthetic demo data: fictional student, not a real person."

# (id, name, program, section, year, attendance, overdue, exam_registration, internal %, marks_note, timetable_note, credits earned, required)
DEMO_STUDENTS = [
    ("KLH-DEMO-001", "Aarav Reddy",    "B.Tech CSE", "CSE-A", 2, 62.0, 0, "complete", 71.0, None, None, 40, 40),                                  # low attendance
    ("KLH-DEMO-002", "Ananya Sharma",  "B.Tech CSE", "CSE-A", 2, 88.0, 3, "complete", 74.0, None, None, 40, 40),                                  # overdue assignments
    ("KLH-DEMO-003", "Rohan Verma",    "B.Tech CSE", "CSE-B", 3, 91.0, 0, "pending",  80.0, None, None, 80, 80),                                  # pending exam registration
    ("KLH-DEMO-004", "Sneha Iyer",     "B.Tech CSE", "CSE-B", 3, 93.0, 0, "complete", 85.0, "Mid-semester marks published for Data Structures: 42/50.", None, 80, 80),   # published marks
    ("KLH-DEMO-005", "Karthik Rao",    "B.Tech ECE", "ECE-A", 1, 86.0, 0, "complete", 69.0, None, "Digital Logic lab moved from Tuesday 10:00 to Thursday 14:00.", 20, 20),   # timetable change
    ("KLH-DEMO-006", "Priya Nair",     "B.Tech ECE", "ECE-A", 1, 84.0, 1, "complete", 38.0, None, None, 20, 20),                                  # low internal marks
    ("KLH-DEMO-007", "Vikram Singh",   "B.Tech CSE", "CSE-C", 4, 82.0, 0, "complete", 66.0, None, None, 108, 150),                                # credit warning
    ("KLH-DEMO-008", "Jaswanth Bhaskar","MBA",        "MBA-A", 2, 71.0, 2, "pending",  44.0, None, "Marketing seminar moved to Room B-204.", 36, 48),  # multiple alerts (renamed from "Meera Joshi"; see RENAMES)
    ("KLH-DEMO-009", "Arjun Patel",    "B.Tech CSE", "CSE-C", 2, 95.0, 0, "complete", 88.0, None, None, 40, 40),                                  # no alerts
    ("KLH-DEMO-010", "Divya Menon",    "MBA",        "MBA-A", 1, 90.0, 0, "complete", 79.0, None, None, 24, 24),                                  # no alerts
]

# Synthetic records renamed after they shipped. `ensure_demo_students` applies each rename to an existing database ONLY while the stored name is still
# exactly the old one, so a name an administrator changed by hand is never overwritten. (student_id, old name, new name)
RENAMES = [("KLH-DEMO-008", "Meera Joshi", "Jaswanth Bhaskar")]
