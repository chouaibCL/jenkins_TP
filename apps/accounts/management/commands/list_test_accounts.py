"""
Management command: list_test_accounts

Lists every CustomUser grouped by role, in a tabular ASCII format with
username and a freshly-set test password printed in plain text.

Django stores passwords as one-way hashes — a stored password cannot be
displayed. This command therefore *resets* every user's password to a
deterministic value before printing it, so the operator has a working
credential for each account during testing.

Defaults:
    --password         test1234
    --skip-staff       (don't touch superusers / staff accounts)
    --no-reset         only list — do not change passwords (passwords
                       column will read "<unchanged>")
    --inactive         include is_active=False users (otherwise hidden)

Examples:
    python manage.py list_test_accounts
    python manage.py list_test_accounts --password ChangeMe123 --inactive
    python manage.py list_test_accounts --no-reset
"""

from django.core.management.base import BaseCommand

from apps.accounts.models import CustomUser, Role


class Command(BaseCommand):
    help = "List all user accounts (one row per user) and optionally reset passwords."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default="test1234",
            help="Password to assign to every listed user (default: test1234).",
        )
        parser.add_argument(
            "--no-reset",
            action="store_true",
            help="Do not touch passwords — only list current users.",
        )
        parser.add_argument(
            "--inactive",
            action="store_true",
            help="Include users with is_active=False.",
        )
        parser.add_argument(
            "--skip-staff",
            action="store_true",
            help="Exclude superusers and is_staff users.",
        )
        parser.add_argument(
            "--role",
            choices=[r.value for r in Role],
            help="Filter to a single role.",
        )

    def handle(self, *args, **opts):
        qs = CustomUser.objects.all().order_by("role", "last_name", "first_name", "username")
        if not opts["inactive"]:
            qs = qs.filter(is_active=True)
        if opts["skip_staff"]:
            qs = qs.exclude(is_superuser=True).exclude(is_staff=True)
        if opts["role"]:
            qs = qs.filter(role=opts["role"])

        users = list(qs)
        if not users:
            self.stdout.write(self.style.WARNING("No users matched the filters."))
            return

        password = opts["password"]
        reset = not opts["no_reset"]

        if reset:
            for u in users:
                u.set_password(password)
            CustomUser.objects.bulk_update(users, ["password"])
            self.stdout.write(self.style.WARNING(
                f"Reset password to {password!r} for {len(users)} user(s)."
            ))

        # Render a fixed-width table.
        rows = []
        for u in users:
            rows.append({
                "id":       str(u.id),
                "role":     u.role,
                "username": u.username,
                "name":     (u.get_full_name() or "—").strip() or "—",
                "active":   "yes" if u.is_active else "no",
                "password": password if reset else "<unchanged>",
            })

        cols = [
            ("id", "ID", 4),
            ("role", "Role", 14),
            ("username", "Username", 32),
            ("name", "Full name", 32),
            ("active", "Active", 7),
            ("password", "Password", 16),
        ]

        # Auto-grow widths to fit the data.
        for key, _label, _w in cols:
            max_data = max((len(r[key]) for r in rows), default=0)
            # mutate the tuple in-place via list trick
        widths = {}
        for key, label, default_w in cols:
            widths[key] = max(default_w, len(label), max((len(r[key]) for r in rows), default=0))

        sep = "+".join("-" * (widths[k] + 2) for k, _, _ in cols)
        sep = f"+{sep}+"

        def line(values):
            cells = " | ".join(values[k].ljust(widths[k]) for k, _, _ in cols)
            return f"| {cells} |"

        header = {k: lbl for k, lbl, _ in cols}
        self.stdout.write(sep)
        self.stdout.write(line(header))
        self.stdout.write(sep)

        prev_role = None
        for r in rows:
            if prev_role is not None and r["role"] != prev_role:
                self.stdout.write(sep)
            self.stdout.write(line(r))
            prev_role = r["role"]
        self.stdout.write(sep)

        # Per-role summary line.
        from collections import Counter
        counts = Counter(r["role"] for r in rows)
        summary = ", ".join(f"{role}: {n}" for role, n in sorted(counts.items()))
        self.stdout.write(self.style.SUCCESS(f"\nTotal: {len(rows)} — {summary}"))
        if reset:
            self.stdout.write(self.style.NOTICE(
                f"All accounts above can now log in with password: {password}"
            ))
