# Northbridge University Portal

A Django-based student portal prototype with student services, administrator
pages, and MySQL-backed data.

## Development setup

Follow [DATABASE_GUIDE.md](DATABASE_GUIDE.md) to configure Python, MySQL, and
the required environment variables, then apply migrations and seed development
data. The project requires `DJANGO_SECRET_KEY` and MySQL connection settings;
do not commit these values or the local database.

This is a development prototype, not a production deployment configuration.

## What is included

- **Profile** - students see their name, email, phone, academic year and an
  automatically calculated GPA. Only the profile picture can be changed by the
  student; name, phone, address and academic year are edited by an administrator.
  Student emails are generated from the student ID and cannot be edited.
- **Course registration** - students register for and drop courses that an
  administrator opened to their academic year (prerequisite, seat and
  time-clash rules are enforced on the server).
- **Administrator tools** - Course Availability (courses per academic year),
  Class Timetable, Exam Schedule, plus the existing courses, students, grades,
  attendance, announcements and requests pages.
- **GPA** - calculated on every page load from enrollment grades
  (credit-hour weighted, 4.0 scale); never stored.
- **OTP** - every one-time password is emailed to the user's registered
  address through the SMTP settings in `.env.example`; codes are never shown
  on a page.

## Upgrading an existing database

```powershell
pip install -r requirements.txt   # adds Pillow for profile pictures
python manage.py migrate          # adds academic years, course availability, profile pictures
```

Migration `0005` sets existing students to **Year 1** and opens every course a
student is already registered in to that student's year, so nothing breaks.
Afterwards, set each student's real year under *Manage Student Accounts* and
choose each year's courses under *Course Availability*.
