import os

from django.core.management.base import BaseCommand

from apps.onboarding import demo


class Command(BaseCommand):
    help = "Create the demo business and staff accounts (skips if they already exist)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            help="Password for all demo accounts (default: $DEMO_PASSWORD, else generated).",
        )

    def handle(self, *args, password=None, **options):
        if demo.demo_exists():
            self.stdout.write("Demo data already exists; nothing to do.")
            return
        password = password or os.environ.get("DEMO_PASSWORD") or demo.generate_password()
        accounts = demo.seed(password)
        self.stdout.write(self.style.SUCCESS(f"Created demo business '{demo.BUSINESS_NAME}'."))
        self.stdout.write("Sign in with any of these accounts:")
        for email, role in accounts:
            self.stdout.write(f"  {email:<22} {role}")
        self.stdout.write(f"Password for all of them: {password}")
        self.stdout.write("Keep it somewhere safe; it is not stored in plain text anywhere.")
