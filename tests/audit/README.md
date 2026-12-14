# Rules audits (2026-12-13)

Scripted hands with expected outcomes. Each prints `[OK ]` or `[MISMATCH]` per case, and includes
deliberately wrong CONTROL expectations that must print MISMATCH. Run against a checkout:

    python tests/audit/audit_rules_1.py <repo path>
    python tests/audit/audit_rules_2.py <repo path>

Not collected by pytest; the permanent rules tests live in tests/test_rules_*.py.
