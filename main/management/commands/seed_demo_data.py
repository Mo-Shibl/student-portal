import random
import secrets
from datetime import date, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from main.models import (
    Announcement,
    Attendance,
    ClassSchedule,
    Course,
    CourseOffering,
    Enrollment,
    Exam,
    PasswordOTP,
    StudentRequest,
    User,
)
from main.seed_utils import generate_egyptian_phone


COURSE_DATA = (
    ("EG-CS101", "Introduction to Computing", 3, None),
    ("EG-MA101", "Foundations of Mathematics", 3, None),
    ("EG-EN101", "Academic Writing", 2, None),
    ("EG-BI101", "General Biology", 3, None),
    ("EG-CS201", "Data Structures", 4, "EG-CS101"),
    ("EG-ST201", "Applied Statistics", 3, "EG-MA101"),
)

EGYPTIAN_AREAS = (
    ("Maadi", "Cairo"),
    ("Nasr City", "Cairo"),
    ("Dokki", "Giza"),
    ("6th of October", "Giza"),
    ("Smouha", "Alexandria"),
    ("Sidi Gaber", "Alexandria"),
    ("Mansoura", "Dakahlia"),
    ("Tanta", "Gharbia"),
    ("Ismailia", "Ismailia"),
    ("Luxor", "Luxor"),
)

EGYPTIAN_STREETS = (
    "Al Tahrir Street",
    "El Nile Street",
    "Ramses Street",
    "Al Geish Street",
    "26th of July Street",
    "Al Corniche Road",
)

EGYPTIAN_INSTRUCTORS = (
    "Dr. Ahmed Hassan",
    "Dr. Mariam Ibrahim",
    "Dr. Omar Mahmoud",
    "Dr. Nour Abdelrahman",
    "Dr. Youssef Ali",
    "Dr. Salma Mostafa",
)

MEETING_DATA = (
    (ClassSchedule.Weekday.MONDAY, time(9, 0), time(10, 30)),
    (ClassSchedule.Weekday.TUESDAY, time(11, 0), time(12, 30)),
    (ClassSchedule.Weekday.WEDNESDAY, time(13, 0), time(14, 30)),
    (ClassSchedule.Weekday.THURSDAY, time(9, 0), time(10, 30)),
    (ClassSchedule.Weekday.SUNDAY, time(10, 0), time(11, 30)),
    (ClassSchedule.Weekday.TUESDAY, time(14, 0), time(15, 30)),
)

DEMO_ATTENDANCE_DATES = (
    date(2025, 9, 1),
    date(2025, 9, 8),
    date(2025, 9, 15),
)


def _egyptian_address(rng):
    area, governorate = rng.choice(EGYPTIAN_AREAS)
    street = rng.choice(EGYPTIAN_STREETS)
    building = rng.randint(1, 180)
    return f"{building} {street}, {area}, {governorate}, Egypt"


def _create_if_missing(model, filters, values):
    instance = model.objects.filter(**filters).first()
    if instance is not None:
        return instance, False

    instance = model(**filters, **values)
    instance.full_clean()
    instance.save()
    return instance, True


class Command(BaseCommand):
    help = "Add consistent Egyptian-style demo records to the development database."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data can only be seeded when DEBUG is enabled.")

        students = list(
            User.objects.filter(role=User.Role.STUDENT).order_by("user_id")
        )
        administrators = list(
            User.objects.filter(role=User.Role.ADMINISTRATOR).order_by("user_id")
        )
        if not students or not administrators:
            raise CommandError(
                "Seed at least one student and one administrator account first."
            )

        counts = {
            "user details": 0,
            "courses": 0,
            "class meetings": 0,
            "enrollments": 0,
            "current demo enrollments": 0,
            "attendance records": 0,
            "exams": 0,
            "announcements": 0,
            "requests": 0,
            "expired OTP records": 0,
        }

        with transaction.atomic():
            users = list(User.objects.order_by("user_id"))
            existing_phones = set(
                User.objects.exclude(phone="").values_list("phone", flat=True)
            )
            for user in users:
                updated_fields = []
                rng = random.Random(f"portal-demo-address:{user.user_id}")
                if not user.phone:
                    user.phone = generate_egyptian_phone(existing_phones)
                    existing_phones.add(user.phone)
                    updated_fields.append("phone")
                if not user.address:
                    user.address = _egyptian_address(rng)
                    updated_fields.append("address")
                if updated_fields:
                    user.save(update_fields=updated_fields)
                    counts["user details"] += 1

                if not PasswordOTP.objects.filter(user=user).exists():
                    otp_created_at = timezone.now() - timedelta(days=1)
                    otp = PasswordOTP(
                        user=user,
                        expires_at=otp_created_at + timedelta(minutes=5),
                        used=True,
                    )
                    otp.set_code(f"{secrets.randbelow(1_000_000):06d}")
                    otp.save()
                    PasswordOTP.objects.filter(pk=otp.pk).update(
                        created_at=otp_created_at
                    )
                    counts["expired OTP records"] += 1

            courses = {}
            for code, name, credits, prerequisite_code in COURSE_DATA:
                course, created = Course.objects.get_or_create(
                    course_code=code,
                    defaults={
                        "course_name": name,
                        "credit_hours": credits,
                        "capacity": max(100, len(students) * len(COURSE_DATA) + 10),
                    },
                )
                courses[code] = course
                counts["courses"] += int(created)
                if created and prerequisite_code:
                    course.prerequisite_course = courses[prerequisite_code]
                    course.save(update_fields=["prerequisite_course"])

            # Students without an academic year become Year 1, and every demo
            # course is opened to each year that has students, so course
            # registration works out of the box.
            User.objects.filter(
                role=User.Role.STUDENT, academic_year__isnull=True
            ).update(academic_year=1)
            for year in set(
                User.objects.filter(role=User.Role.STUDENT).values_list(
                    "academic_year", flat=True
                )
            ):
                for course in courses.values():
                    CourseOffering.objects.get_or_create(
                        course=course, academic_year=year
                    )

            for index, (code, _, _, _) in enumerate(COURSE_DATA):
                course = courses[code]
                weekday, start_time, end_time = MEETING_DATA[index]
                _, created = _create_if_missing(
                    ClassSchedule,
                    {
                        "course": course,
                        "weekday": weekday,
                        "start_time": start_time,
                    },
                    {
                        "end_time": end_time,
                        "location": f"Cairo Campus, Building {index + 1}, Room 10{index + 1}",
                        "instructor": EGYPTIAN_INSTRUCTORS[index],
                    },
                )
                counts["class meetings"] += int(created)

                if not Exam.objects.filter(course=course).exists():
                    Exam.objects.create(
                        course=course,
                        exam_date=timezone.localdate() + timedelta(days=30 + index * 3),
                        exam_time=time(9 + index % 4, 0),
                        location=f"Cairo Campus, Examination Hall {index + 1}",
                    )
                    counts["exams"] += 1

            for admin in administrators:
                for notice_index, (title, content) in enumerate(
                    (
                        (
                            "Cairo campus student services",
                            "Student Affairs is available Sunday through Thursday for academic support.",
                        ),
                        (
                            "Academic records update",
                            "Students can review course information and results through the university portal.",
                        ),
                    ),
                    start=1,
                ):
                    _, created = _create_if_missing(
                        Announcement,
                        {"admin": admin, "title": f"Demo {admin.user_id} {notice_index}: {title}"},
                        {"content": content},
                    )
                    counts["announcements"] += int(created)

            for student_index, student in enumerate(students):
                rng = random.Random(f"portal-demo-academic:{student.user_id}")
                enrollments = {}
                for index, (code, _, _, _) in enumerate(COURSE_DATA):
                    course = courses[code]
                    prerequisite_code = COURSE_DATA[index][3]
                    if (
                        prerequisite_code
                        and enrollments[prerequisite_code].status
                        != Enrollment.Status.PASSED
                    ):
                        continue

                    if code == "EG-CS201":
                        status = Enrollment.Status.REGISTERED
                        grade = None
                    elif index < 4:
                        status = Enrollment.Status.PASSED
                        grade = Decimal(rng.randint(65, 99))
                    else:
                        status = rng.choice(
                            (
                                Enrollment.Status.REGISTERED,
                                Enrollment.Status.PASSED,
                                Enrollment.Status.FAILED,
                                Enrollment.Status.DROPPED,
                            )
                        )
                        if status == Enrollment.Status.PASSED:
                            grade = Decimal(rng.randint(60, 99))
                        elif status == Enrollment.Status.FAILED:
                            grade = Decimal(rng.randint(0, 59))
                        else:
                            grade = None

                    enrollment, created = _create_if_missing(
                        Enrollment,
                        {"student": student, "course": course},
                        {"status": status, "grade": grade},
                    )
                    enrollments[code] = enrollment
                    counts["enrollments"] += int(created)
                    if code == "EG-CS201" and (
                        enrollment.status != Enrollment.Status.REGISTERED
                        or enrollment.grade is not None
                    ):
                        enrollment.status = Enrollment.Status.REGISTERED
                        enrollment.grade = None
                        enrollment.save(update_fields=["status", "grade"])
                        counts["current demo enrollments"] += 1

                    if enrollment.status != Enrollment.Status.DROPPED:
                        for attendance_date in DEMO_ATTENDANCE_DATES:
                            _, attendance_created = _create_if_missing(
                                Attendance,
                                {"enrollment": enrollment, "date": attendance_date},
                                {
                                    "status": rng.choice(
                                        Attendance.Status.values
                                    )
                                },
                            )
                            counts["attendance records"] += int(attendance_created)

                reviewer = administrators[student_index % len(administrators)]
                request_data = (
                    (
                        StudentRequest.Type.REQUEST,
                        f"Demo academic advising request {student.user_id}",
                        StudentRequest.Status.APPROVED,
                        reviewer,
                        timezone.now() - timedelta(days=2),
                    ),
                    (
                        StudentRequest.Type.COMPLAINT,
                        f"Demo campus service feedback {student.user_id}",
                        StudentRequest.Status.PENDING,
                        None,
                        None,
                    ),
                )
                for request_type, subject, status, reviewed_by, reviewed_at in request_data:
                    _, created = _create_if_missing(
                        StudentRequest,
                        {"student": student, "subject": subject},
                        {
                            "request_type": request_type,
                            "details": (
                                f"Demo data for {student.full_name}; please review "
                                "the student service at Cairo campus."
                            ),
                            "status": status,
                            "reviewed_by": reviewed_by,
                            "reviewed_at": reviewed_at,
                        },
                    )
                    counts["requests"] += int(created)

            registered_courses = list(
                Course.objects.filter(
                    enrollments__status=Enrollment.Status.REGISTERED
                )
                .distinct()
                .order_by("course_code")
            )
            enrolled_students_by_course = {
                course.pk: set(
                    Enrollment.objects.filter(
                        course=course,
                        status=Enrollment.Status.REGISTERED,
                    ).values_list("student_id", flat=True)
                )
                for course in registered_courses
            }
            existing_meetings = list(
                ClassSchedule.objects.select_related("course")
            )
            meeting_days = (
                ClassSchedule.Weekday.SUNDAY,
                ClassSchedule.Weekday.MONDAY,
                ClassSchedule.Weekday.TUESDAY,
                ClassSchedule.Weekday.WEDNESDAY,
                ClassSchedule.Weekday.THURSDAY,
            )
            meeting_times = (
                (time(8, 0), time(9, 30)),
                (time(9, 45), time(11, 15)),
                (time(11, 30), time(13, 0)),
                (time(13, 15), time(14, 45)),
                (time(15, 0), time(16, 30)),
                (time(16, 45), time(18, 15)),
            )
            slot_index = 0
            for course_index, course in enumerate(registered_courses):
                if not any(meeting.course_id == course.course_id for meeting in existing_meetings):
                    available_slot = None
                    for offset in range(len(meeting_days) * len(meeting_times)):
                        candidate_index = (slot_index + offset) % (
                            len(meeting_days) * len(meeting_times)
                        )
                        weekday = meeting_days[candidate_index // len(meeting_times)]
                        start_time, end_time = meeting_times[
                            candidate_index % len(meeting_times)
                        ]
                        student_ids = enrolled_students_by_course[course.pk]
                        has_conflict = any(
                            meeting.weekday == weekday
                            and start_time < meeting.end_time
                            and meeting.start_time < end_time
                            and student_ids
                            & enrolled_students_by_course.get(
                                meeting.course_id,
                                set(),
                            )
                            for meeting in existing_meetings
                        )
                        if not has_conflict:
                            available_slot = (
                                candidate_index,
                                weekday,
                                start_time,
                                end_time,
                            )
                            break

                    if available_slot is None:
                        raise CommandError(
                            "No conflict-free weekly meeting slot is available "
                            f"for registered course {course.course_code}."
                        )

                    slot_index, weekday, start_time, end_time = available_slot
                    slot_index += 1
                    meeting = ClassSchedule(
                        course=course,
                        weekday=weekday,
                        start_time=start_time,
                        end_time=end_time,
                        location=(
                            f"Cairo Campus, Building "
                            f"{course_index % 10 + 1}, Room 2{course_index % 10 + 1}"
                        ),
                        instructor=EGYPTIAN_INSTRUCTORS[
                            course_index % len(EGYPTIAN_INSTRUCTORS)
                        ],
                    )
                    meeting.full_clean()
                    meeting.save()
                    existing_meetings.append(meeting)
                    counts["class meetings"] += 1

                if not Exam.objects.filter(course=course).exists():
                    Exam.objects.create(
                        course=course,
                        exam_date=timezone.localdate()
                        + timedelta(days=30 + course_index * 2),
                        exam_time=time(9 + course_index % 4, 0),
                        location=(
                            f"Cairo Campus, Examination Hall "
                            f"{course_index % 10 + 1}"
                        ),
                    )
                    counts["exams"] += 1

        self.stdout.write(self.style.SUCCESS("Demo data seeding complete."))
        for label, count in counts.items():
            action = "normalized" if label == "current demo enrollments" else "added"
            self.stdout.write(f"  {label}: {count} {action}")
