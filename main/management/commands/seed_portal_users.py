import secrets

from django.core.management.base import BaseCommand
from django.db import transaction

from main.models import User
from main.seed_utils import generate_egyptian_phone


INITIAL_USERS = [
    ("100231", "Ahmed Mohamed Hassan", "Student", True),
    ("100232", "Mariam Mahmoud Ibrahim", "Student", True),
    ("100233", "Omar Khaled El-Sayed", "Student", False),
    ("100234", "Nour Tarek Abdelrahman", "Student", False),
    ("100235", "Youssef Hossam Farouk", "Student", True),
    ("100236", "Salma Ali Mostafa", "Student", False),
    ("100237", "Mostafa Amr Gaber", "Student", True),
    ("100238", "Haidy Samir Nasser", "Student", False),
    ("900001", "Dr. Hany Fathy Mansour", "Administrator", False),
    ("900002", "Dalia Wael Shafik", "Administrator", False),
    ("111111", "Test Student", "Student", True),
    ("000000", "Test Administrator", "Administrator", False),
]


class Command(BaseCommand):
    help = "Create initial portal accounts and fill missing phone numbers."

    def handle(self, *args, **options):
        created_accounts = []
        skipped_ids = []
        existing_phones = set(
            User.objects.exclude(phone="").values_list("phone", flat=True)
        )

        with transaction.atomic():
            for user_id, full_name, role, first_login in INITIAL_USERS:
                existing_user = User.objects.filter(user_id=user_id).first()
                if existing_user is not None:
                    if (
                        existing_user.role == User.Role.STUDENT
                        and existing_user.academic_year is None
                    ):
                        existing_user.academic_year = 1
                        existing_user.save(update_fields=["academic_year"])
                    if not existing_user.phone:
                        existing_user.phone = generate_egyptian_phone(existing_phones)
                        existing_phones.add(existing_user.phone)
                        existing_user.save(update_fields=["phone"])
                    skipped_ids.append(user_id)
                    continue

                password = secrets.token_urlsafe(18)
                user_role = User.Role(role)
                email = User.student_email_for(user_id)
                user = User.objects.create_user(
                    user_id=user_id,
                    full_name=full_name,
                    password=password,
                    role=user_role,
                    email=email,
                    first_login=first_login,
                    phone=generate_egyptian_phone(existing_phones),
                    academic_year=1 if user_role == User.Role.STUDENT else None,
                )
                existing_phones.add(user.phone)
                created_accounts.append((user, password))

        if created_accounts:
            self.stdout.write(self.style.SUCCESS("New account credentials (shown only once):"))
            self.stdout.write("ID       | Role          | First login | Password")
            for user, password in created_accounts:
                self.stdout.write(
                    f"{user.user_id} | {user.role:<13} | "
                    f"{str(user.first_login):<11} | {password}"
                )
            self.stdout.write(
                self.style.WARNING(
                    "Save these passwords securely now. They are not stored in a file."
                )
            )
        else:
            self.stdout.write("No accounts were created.")

        if skipped_ids:
            self.stdout.write(
                self.style.WARNING(
                    "Existing account IDs were skipped and their passwords were not changed: "
                    + ", ".join(skipped_ids)
                )
            )
