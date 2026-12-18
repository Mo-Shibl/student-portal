# Django database guide

This guide explains the database models in `main/models.py`, how Django creates
their MySQL tables, and how to inspect and query them from VS Code.

## Tables and relationships

| Table | Purpose and relationships |
| --- | --- |
| `users` | Student and administrator accounts. `user_id` is the supplied login ID and primary key. Student email is generated as `<user_id>@edu.eg.com`. |
| `password_otp` | Hashed, expiring, single-use password recovery codes. Each code belongs to a user. |
| `courses` | Course catalog, including a unique course code and an optional prerequisite course. |
| `class_schedules` | Recurring weekday meeting times, room, and optional instructor for a course. |
| `enrollments` | Links students to courses and stores grade and enrollment status. A student can have one row per course. |
| `attendance` | Attendance entries for an enrollment. Duplicate entries for the same enrollment and date are prevented. |
| `announcements` | Announcements authored by an administrator. |
| `requests` | Student requests or complaints, with subject, details, status, and optional administrator reviewer/review time. |
| `course_offerings` | Which courses are open to which academic year (unique course + year). Students can only see and register for courses offered to their `users.academic_year`. |
| `exams` | Exam date, time, and location for a course. This existing table powers the student exam schedule. |

### Implementation notes

- Django creates the tables from the model definitions and migrations; do not
  create these tables manually with SQL.
- `main.User` is this project's account-data model, not Django's built-in
  `auth.User`. The portal uses its own role-aware login session; it does not
  integrate these accounts with Django's built-in admin authentication.
- `User.password_hash` stores a Django password hash. Create or change a
  password with `user.set_password(...)`, then save the user. Verify it with
  `user.check_password(...)`. Never put a plain-text password in this column.
- Student email is generated automatically by `User.objects.create_user(...)`.
  Administrator accounts require an email address and have `first_login=False`.
- `first_login` defaults to true for student accounts created through the
  manager. Student first-login password changes and role-specific sign-in are
  enforced by the portal views. Authenticated student and administrator
  password changes use the same emailed OTP verification and password
  validation as account recovery.
- Student passwords must be at least 8 characters and contain an uppercase
  letter, a lowercase letter, a number, and a symbol. The same validator is
  used for first-login password changes and OTP-based password resets.
- OTP values are stored as hashes in `otp_code_hash`. The password-recovery
  views generate, email, verify, and consume expiring codes. Local development
  uses Django's console email backend; request rate-limiting still needs to be
  added before production use.
- `course_code` was added because course search and the existing pages identify
  courses by codes such as `CS101`.
- Enrollment uniqueness currently prevents a student from enrolling in the
  same course twice. There is no semester/term table yet, so retaking a course
  in a different term needs that table and a revised uniqueness rule.
- `clean()` checks that enrollment/request owners are students and announcement
  authors/request reviewers are administrators. Call `full_clean()` in custom
  write services when performing these operations; Django does not call
  `clean()` automatically on every `save()`.
- Requests accept only the `Request` and `Complaint` types. The model's subject
  field permits old rows without a subject, while the student submission form
  requires it.
- The student Grades page reads numeric enrollment grades as percentages and
  maps them to a 4.0 GPA scale (A 93+, A- 90+, B+ 87+, B 83+, B- 80+, C+ 77+,
  C 73+, D 60+, otherwise F). Cumulative GPA is weighted by course credit
  hours. Confirm these cutoffs with the university before using the GPA as an
  official academic calculation.
- `users.academic_year` (1-6, students only) and `users.profile_picture` were
  added. Students may change only their picture (JPEG/PNG/WebP, max 2 MB,
  stored under `media/profile_pictures/<id>/`); name, phone, address and
  academic year are administrator-only. The student Profile page reads the
  signed-in student's name, ID, and phone from `users`. Phone is already part of the `users` table; the seed command
  generates Egyptian-format mobile numbers for new accounts and fills blank
  numbers on existing seeded accounts without replacing entered values. GPA is
  calculated from that student's graded rows in `enrollments` using the same
  scale as Grades; GPA is not stored separately, so it cannot become stale.
- Student Announcements reads the `announcements` table. Weekly Schedule reads
  recurring `class_schedules` entries for the student's registered courses. A
  meeting is linked to a course, and students see it through their enrollment.

## One-time VS Code setup

1. Open `W:\Coding\HTML\django-project` as the VS Code workspace folder.
2. Open **Terminal → New Terminal** and activate the project's virtual
   environment:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

3. If prompted to choose a Python interpreter, use **Ctrl+Shift+P** →
   **Python: Select Interpreter** and choose:
   `W:\Coding\HTML\django-project\.venv\Scripts\python.exe`.
4. Ensure MySQL Server is running and create the database once:

   ```powershell
   & "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p -e "CREATE DATABASE IF NOT EXISTS django_project CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
   ```

   Type the MySQL root password when prompted. This command creates the
   database, not the application tables.
5. In that same VS Code terminal, set the connection variables. Use your
   actual local MySQL username and password; do not commit them to source
   control:

   ```powershell
   $env:MYSQL_DATABASE = "django_project"
   $env:MYSQL_USER = "root"
   $secure = Read-Host "MySQL password" -AsSecureString
   $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
   try { $env:MYSQL_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
   finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
   $env:MYSQL_HOST = "127.0.0.1"
   $env:MYSQL_PORT = "3306"
   $env:DJANGO_SECRET_KEY = & .\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
   ```

   Django's signing key is generated locally rather than stored in source
   control. These settings apply only to this terminal; set them again after
   opening a new terminal. Changing the signing key invalidates existing
   sessions.

## Create or update the tables

Run these commands from `W:\Coding\HTML\django-project`:

```powershell
python manage.py migrate
python manage.py showmigrations
```

The initial migration is already in `main/migrations/0001_initial.py`.
`migrate` applies it to MySQL. When you change models in the future, first run
`python manage.py makemigrations main`, review and keep the new migration file,
then run `python manage.py migrate`.

To check the Django configuration:

```powershell
python manage.py check
```

To run the model tests:

```powershell
python manage.py test main
```

## Create accounts and query with Django

The portal routes include authentication and the requested student services:

| Route | Purpose |
| --- | --- |
| `/` | Choose Student or Administrator. |
| `/student/login/` | Student sign-in; redirects first-time students to mandatory password change. |
| `/administrator/login/` | Administrator sign-in. |
| `/student/home/` | Student landing page after sign-in. |
| `/administrator/home/` | Administrator landing page after sign-in. |
| `/student/profile/` | View the signed-in student's details and GPA; upload or remove the profile picture. |
| `/student/announcements/` | Read announcements stored in the database, newest first. |
| `/student/requests/` | Submit a request or complaint. |
| `/student/schedule/` | View recurring class meetings for registered courses. |
| `/student/courses/` | Register for / drop courses offered to the student's academic year. |
| `/student/grades/` | View course grades and credit-weighted GPA. |
| `/student/exams/` | View exams for registered courses; uses the existing `exams` table. |
| `/student/first-login/` | Set a permanent student password after first sign-in. |
| `/student/password/change/` | Request a student password-change OTP. |
| `/password/change/` | Start an authenticated student or administrator password change. |
| `/student/password/verify/` | Verify the one-time code. |
| `/student/password/reset/` | Set the new password after OTP verification. |
| `/logout/` | End the portal session (POST only). |
| `/administrator/requests/` | List student requests/complaints and approve or reject them (status, reviewer and time are stored). |
| `/administrator/announcements/` | Add, edit and delete announcements (students read the same table). |
| `/administrator/courses/` | Add, edit and delete courses, including an optional weekly meeting and exam. |
| `/administrator/offerings/` | Choose the courses available to each academic year. |
| `/administrator/timetable/` | Create, edit and delete the weekly class timetable (room and instructor clashes are rejected). |
| `/administrator/exams/` | Create, edit and delete exam dates, times and locations (room clashes are rejected). |
| `/administrator/students/` | Create students (temporary password shown once), edit name/phone/address, register or drop courses. |
| `/administrator/grades/` | Student -> course -> grade (0-100); sets Passed/Failed and shows the recalculated GPA. |
| `/administrator/attendance/` | Student -> course -> date and Present/Absent/Late; saving the same date again updates it. |

Run the app and open `http://127.0.0.1:8000/` to use these Django pages. Opening
the HTML files directly from File Explorer does not send their forms to Django.
After successful sign-in, students and administrators are sent to their
role-specific, authenticated home dashboards. The student request, grades,
profile, announcements, weekly schedule, exam schedule, and
password-change pages are backed by Django, and so are all administrator
services listed above. Both roles read and write the same tables, so an
administrator's change is visible to students on their next page load. GPA is
never stored; it is always calculated from enrollments (`main/services.py`).
A grade of 60 or more is a Pass. Saving a grade sets the enrollment status to
Passed or Failed. Deleting a course also removes its enrollments, grades,
attendance, meetings and exams.
The seeded test user `111111` is named `Test Student`; running
`seed_portal_users` assigns an Egyptian-format phone number if it is blank.
The command does not create grades, so its GPA remains unavailable until graded
enrollments are added. Its database-backed profile therefore shows stored
account and enrollment data rather than the old static Jordan Mitchell sample.
For first-login testing, ensure that student's `first_login` column is `1`.
For example, set test student `111111` with:

```powershell
python manage.py shell -c "from main.models import User; User.objects.filter(user_id='111111', role='Student').update(first_login=True)"
```

The login redirects the student to the password form, and the student cannot
open their portal home until the password is changed. No new schema migration is
needed for this flag; it is already included in the initial migration.

OTP messages are sent by email only, through the SMTP server configured with
the `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
`EMAIL_USE_TLS` and `DEFAULT_FROM_EMAIL` environment variables (see
`.env.example`). The code is never displayed in the portal or printed to the
console. If the mail server rejects or cannot be reached, the user is told the
code could not be sent and the unsent code is discarded. Student emails use
`STUDENT_EMAIL_DOMAIN` (default `edu.eg.com`); it must be a domain whose
mailboxes really receive mail, or OTPs cannot be delivered.

### Provision initial accounts

There is no public signup route. Create the initial student and administrator
accounts from the VS Code terminal after applying the database migration:

```powershell
python manage.py seed_portal_users
```

The command creates the supplied accounts, including test student `111111`
and test administrator `000000`, generates an Egyptian-format mobile number
and a random password for each new account, hashes the password, and prints it
once in that terminal. Save the output securely so the credentials can be
distributed. The command does not write passwords to a file. Existing user IDs
are skipped without changing their names or passwords; only a blank phone
number is filled. Existing phone numbers are preserved, so rerunning the
command will not replace entered contact details or reset accounts. Student
emails are generated from IDs; the supplied `first_login` values are preserved.
Admin passwords are not changeable through the portal.

Do not paste generated passwords into chat, screenshots, or source control.

### Add Egyptian-style development demo records

After migrations are applied and at least one student and one administrator
account exist, run:

```powershell
python manage.py seed_demo_data
```

This development-only command adds related demo data for every existing portal
user. It fills blank phone and address fields with Egyptian-format values while
preserving names, passwords, and existing contact details. It creates a course
catalog with prerequisites, class meetings, exams, student enrollments and
attendance, administrator announcements, student requests, and used/expired
OTP history records. Grades are consistent with enrollment status, and
prerequisites are satisfied before dependent-course enrollments are added.
Each demo student has a current registration in `EG-CS201`; if that demo
enrollment already exists with a different status, the command normalizes it
to registered and clears its grade. For every registered course in the
database, the command fills in a missing weekly class meeting and exam while
preserving any existing schedule or exam records. Rerun this command after
applying migrations to populate empty schedule pages.

The command is additive and idempotent: rerunning it does not duplicate its
demo records or replace existing rows. It refuses to run when `DEBUG` is false.
It does not populate Django's internal migration, content-type, permission, or
session tables; those are managed by Django itself. These are fabricated
development records, not official academic or contact data.

To create one additional account manually instead, use `python manage.py shell`
and the `User.objects.create_user(...)` examples below.

### Use the Django shell

Start the Django shell:

```powershell
python manage.py shell
```

Then run Python ORM examples:

```python
from main.models import User, Course, Enrollment, PasswordOTP
from django.utils import timezone
from datetime import timedelta

# Add a student with a generated email and a hashed temporary password.
student = User.objects.create_user(
    user_id="202410284",
    full_name="Jordan Mitchell",
    password="ReplaceWithATemporaryPassword",
)

# Add an administrator (administrator emails are supplied, not generated).
admin = User.objects.create_user(
    user_id="ADMIN01",
    full_name="Portal Administrator",
    email="admin@example.edu",
    password="ReplaceWithAnAdminPassword",
    role=User.Role.ADMINISTRATOR,
)

# Check credentials without reading the stored hash.
student.check_password("ReplaceWithATemporaryPassword")

# Add a course and enroll a student.
course = Course.objects.create(
    course_code="CS101",
    course_name="Introduction to Computer Science",
    credit_hours=3,
    capacity=40,
)
enrollment = Enrollment.objects.create(student=student, course=course)

# List a student's current enrollments.
Enrollment.objects.filter(
    student=student,
    status=Enrollment.Status.REGISTERED,
).select_related("course")

# Create and verify a short-lived OTP. Email delivery is not implemented here.
otp = PasswordOTP(
    user=student,
    expires_at=timezone.now() + timedelta(minutes=5),
)
otp.set_code("123456")
otp.save()
otp.verify_code("123456")
```

Do not use the example passwords in a real environment. Real accounts should
receive unique credentials through a secure provisioning process.

## Inspect and run SQL against MySQL

Connect using Django's configured database settings:

```powershell
python manage.py dbshell
```

If PowerShell reports that `mysql` is not on `PATH`, add the MySQL client folder
for the current terminal and retry:

```powershell
$env:Path = "C:\Program Files\MySQL\MySQL Server 8.0\bin;$env:Path"
python manage.py dbshell
```

Useful read-only checks:

```sql
SHOW TABLES;
DESCRIBE users;
DESCRIBE password_otp;
DESCRIBE courses;
DESCRIBE class_schedules;
DESCRIBE enrollments;
DESCRIBE attendance;
DESCRIBE announcements;
DESCRIBE requests;
DESCRIBE exams;

SELECT user_id, full_name, email, role, first_login
FROM users;

SELECT e.enrollment_id, e.student_id, c.course_code, c.course_name, e.grade, e.status
FROM enrollments AS e
JOIN courses AS c ON c.course_id = e.course_id
WHERE e.student_id = '202410284';

SELECT a.announcement_id, a.title, a.created_at, u.full_name AS administrator
FROM announcements AS a
JOIN users AS u ON u.user_id = a.admin_id
ORDER BY a.created_at DESC;

SELECT exam_date, exam_time, location
FROM exams
WHERE course_id = 1
ORDER BY exam_date, exam_time;
```

Use the Django ORM or migrations for application changes. Avoid editing schema
with manual `ALTER TABLE` statements because those changes are not recorded in
Django's migration history.

## View MySQL from VS Code (optional)

Django does not need a VS Code database extension to connect; `config/settings.py`
and the environment variables above provide the connection. For a graphical
database browser, install a MySQL-compatible VS Code extension, create a
connection to host `127.0.0.1`, port `3306`, database `django_project`, and enter
the same MySQL username/password locally. Do not save or share credentials in
the project files.
