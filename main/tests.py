from io import StringIO
import re
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Announcement,
    Attendance,
    ClassSchedule,
    Course,
    Enrollment,
    Exam,
    PasswordOTP,
    StudentRequest,
    User,
)


class UserModelTests(TestCase):
    def test_student_email_and_password_are_prepared_by_manager(self):
        user = User.objects.create_user(
            user_id="202410284",
            full_name="Jordan Mitchell",
            password="TempPassword123!",
        )

        self.assertEqual(user.email, "202410284@edu.eg.com")
        self.assertEqual(user.role, User.Role.STUDENT)
        self.assertTrue(user.first_login)
        self.assertNotEqual(user.password_hash, "TempPassword123!")
        self.assertTrue(user.check_password("TempPassword123!"))
        self.assertFalse(user.check_password("wrong-password"))

    def test_administrator_password_is_not_first_login_password(self):
        user = User.objects.create_user(
            user_id="ADMIN01",
            full_name="Portal Administrator",
            password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR,
            email="admin@example.edu",
        )

        self.assertFalse(user.first_login)


class PasswordOTPTests(TestCase):
    def test_code_verification_checks_hash_expiration_and_used_flag(self):
        user = User.objects.create_user(
            user_id="202410285",
            full_name="Taylor Student",
            password="TempPassword123!",
        )
        otp = PasswordOTP(
            user=user,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        otp.set_code("123456")

        self.assertTrue(otp.verify_code("123456"))
        self.assertFalse(otp.verify_code("000000"))

        otp.used = True
        self.assertFalse(otp.verify_code("123456"))


class EnrollmentConstraintTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            user_id="202410286",
            full_name="Morgan Student",
            password="TempPassword123!",
        )
        self.course = Course.objects.create(
            course_code="CS101",
            course_name="Introduction to Computer Science",
            credit_hours=3,
            capacity=40,
        )
        self.enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
        )

    def test_student_cannot_have_duplicate_enrollment_for_course(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Enrollment.objects.create(student=self.student, course=self.course)

    def test_attendance_is_unique_per_enrollment_and_date(self):
        attendance_date = timezone.localdate()
        Attendance.objects.create(
            enrollment=self.enrollment,
            date=attendance_date,
            status=Attendance.Status.PRESENT,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Attendance.objects.create(
                    enrollment=self.enrollment,
                    date=attendance_date,
                    status=Attendance.Status.ABSENT,
                )


class AuthenticationViewTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            user_id="202410287",
            full_name="Alex Student",
            password="TempPassword123!",
        )
        self.admin = User.objects.create_user(
            user_id="ADMIN02",
            full_name="Portal Administrator",
            password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR,
            email="admin2@example.edu",
        )

    def test_student_login_requires_first_login_password_change(self):
        response = self.client.post(
            reverse("student_login"),
            {"university_id": self.student.user_id, "password": "TempPassword123!"},
        )

        self.assertRedirects(response, reverse("student_first_login"))
        response = self.client.get(reverse("student_first_login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose a new password")
        self.assertContains(response, "At least 8 characters")

        response = self.client.post(
            reverse("student_first_login"),
            {
                "new_password": "lowercaseonly",
                "confirm_password": "lowercaseonly",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "an uppercase letter")

        response = self.client.post(
            reverse("student_first_login"),
            {
                "new_password": "NewStudentPassword!234",
                "confirm_password": "NewStudentPassword!234",
            },
        )

        self.assertRedirects(response, reverse("student_home"))
        self.student.refresh_from_db()
        self.assertFalse(self.student.first_login)
        self.assertTrue(self.student.check_password("NewStudentPassword!234"))
        response = self.client.get(reverse("student_home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alex Student")
        self.assertContains(response, reverse("portal_logout"))

    def test_student_with_first_login_flag_cannot_skip_password_change(self):
        response = self.client.post(
            reverse("student_login"),
            {"university_id": self.student.user_id, "password": "TempPassword123!"},
        )
        self.assertRedirects(response, reverse("student_first_login"))

        response = self.client.get(reverse("student_home"))
        self.assertRedirects(response, reverse("student_first_login"))

    def test_student_credentials_cannot_sign_in_as_administrator(self):
        response = self.client.post(
            reverse("administrator_login"),
            {"admin_id": self.student.user_id, "password": "TempPassword123!"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid ID or password.")

        response = self.client.post(
            reverse("administrator_login"),
            {"admin_id": self.admin.user_id, "password": "AdminPassword123!"},
        )
        self.assertRedirects(response, reverse("administrator_home"))
        response = self.client.get(reverse("administrator_home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Portal Administrator")
        self.assertContains(response, reverse("portal_logout"))

    def test_signing_out_returns_to_role_selection_and_protects_home(self):
        self.client.post(
            reverse("administrator_login"),
            {"admin_id": self.admin.user_id, "password": "AdminPassword123!"},
        )

        response = self.client.post(reverse("portal_logout"))

        self.assertRedirects(response, reverse("role_selection"))
        response = self.client.get(reverse("administrator_home"))
        self.assertRedirects(response, reverse("administrator_login"))

    def test_student_home_links_requested_services_and_removes_registration(self):
        self.student.first_login = False
        self.student.save(update_fields=["first_login"])
        session = self.client.session
        session["portal_user_id"] = self.student.user_id
        session["portal_role"] = User.Role.STUDENT
        session.save()

        response = self.client.get(reverse("student_home"))

        self.assertContains(response, reverse("student_request"))
        self.assertContains(response, reverse("student_profile"))
        self.assertContains(response, reverse("student_grades"))
        self.assertContains(response, reverse("student_exam_schedule"))
        self.assertContains(response, reverse("authenticated_password_change"))
        self.assertNotContains(response, "Register / Drop Courses")
        self.assertNotContains(response, "Grades &amp; Transcript")
        self.assertContains(response, "8 services")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_student_can_reset_password_with_one_time_code(self):
        response = self.client.post(
            reverse("password_change_request"),
            {"university_id": self.student.user_id},
        )

        self.assertRedirects(response, reverse("verify_password_otp"))
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()

        response = self.client.post(reverse("verify_password_otp"), {"otp": code})
        self.assertRedirects(response, reverse("reset_student_password"))
        otp = self.student.password_otps.get()
        self.assertTrue(otp.used)

        response = self.client.post(
            reverse("reset_student_password"),
            {
                "new_password": "lowercaseonly",
                "confirm_password": "lowercaseonly",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "a number")

        response = self.client.post(
            reverse("reset_student_password"),
            {
                "new_password": "RecoveredStudentPassword!234",
                "confirm_password": "RecoveredStudentPassword!234",
            },
        )
        self.assertRedirects(response, reverse("password_updated"))
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password("RecoveredStudentPassword!234"))

    def test_unknown_student_id_shows_error_without_sending_email(self):
        # Activity diagram: Enter Student ID -> Valid? [No] -> Display Error Message.
        response = self.client.post(
            reverse("password_change_request"),
            {"university_id": "999999"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No student account was found with that ID.")
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.get(reverse("verify_password_otp"))
        self.assertRedirects(response, reverse("password_change_request"))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_authenticated_password_change_reuses_otp_flow_for_student_and_admin(self):
        self.student.first_login = False
        self.student.save(update_fields=["first_login"])

        for user, role, home_name, new_password in (
            (self.student, User.Role.STUDENT, "student_home", "StudentNewPassword!234"),
            (self.admin, User.Role.ADMINISTRATOR, "administrator_home", "AdminNewPassword!234"),
        ):
            with self.subTest(role=role):
                mail.outbox.clear()
                session = self.client.session
                session["portal_user_id"] = user.user_id
                session["portal_role"] = role
                session.save()

                response = self.client.post(reverse("authenticated_password_change"))
                self.assertRedirects(response, reverse("verify_password_otp"))
                self.assertEqual(len(mail.outbox), 1)
                code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()

                response = self.client.post(reverse("verify_password_otp"), {"otp": code})
                self.assertRedirects(response, reverse("reset_student_password"))
                response = self.client.post(
                    reverse("reset_student_password"),
                    {
                        "new_password": new_password,
                        "confirm_password": new_password,
                    },
                )
                self.assertRedirects(response, reverse(home_name))
                user.refresh_from_db()
                self.assertTrue(user.check_password(new_password))
                self.assertEqual(self.client.session["portal_user_id"], user.user_id)
                self.assertEqual(self.client.session["portal_role"], role)


class StudentServiceViewTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            user_id="202410288",
            full_name="Casey Student",
            password="TempPassword123!",
            first_login=False,
        )
        session = self.client.session
        session["portal_user_id"] = self.student.user_id
        session["portal_role"] = User.Role.STUDENT
        session.save()
        self.course = Course.objects.create(
            course_code="CS201",
            course_name="Data Structures",
            credit_hours=3,
            capacity=30,
        )

    def test_student_home_links_every_service_to_django_routes(self):
        response = self.client.get(reverse("student_home"))

        for route_name in (
            "student_profile",
            "student_announcements",
            "student_request",
            "student_weekly_schedule",
            "student_exam_schedule",
            "student_grades",
            "authenticated_password_change",
        ):
            self.assertContains(response, f'href="{reverse(route_name)}"')
        self.assertNotContains(response, "student-announcements.html")
        self.assertNotContains(response, "student-courses.html")
        self.assertNotContains(response, "student-schedule.html")
        self.assertNotContains(response, "Browse &amp; Search Courses")
        self.assertContains(response, "8 services")
        # Course registration (restricted to the student's academic year) is a student service.
        self.assertContains(response, f'href="{reverse("student_courses")}"')

    def test_student_request_accepts_only_request_or_complaint_and_persists(self):
        response = self.client.post(
            reverse("student_request"),
            {
                "request_type": "Complaint",
                "subject": "Lab access",
                "details": "My card does not open the lab.",
            },
        )

        self.assertRedirects(response, reverse("student_request"))
        submission = StudentRequest.objects.get(student=self.student)
        self.assertEqual(submission.request_type, StudentRequest.Type.COMPLAINT)
        self.assertEqual(submission.subject, "Lab access")
        self.assertEqual(submission.status, StudentRequest.Status.PENDING)

        response = self.client.post(
            reverse("student_request"),
            {
                "request_type": "Academic Request",
                "subject": "Invalid type",
                "details": "This value is no longer supported.",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not a valid choice")
        self.assertEqual(StudentRequest.objects.count(), 1)

        response = self.client.post(
            reverse("student_request"),
            {
                "request_type": "Request",
                "subject": "   ",
                "details": "A subject is required.",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A subject is required.")
        self.assertEqual(StudentRequest.objects.count(), 1)

    def test_grades_are_credit_weighted_and_exam_schedule_is_for_registered_courses(self):
        second_course = Course.objects.create(
            course_code="MATH210",
            course_name="Linear Algebra",
            credit_hours=1,
            capacity=25,
        )
        Enrollment.objects.create(
            student=self.student,
            course=self.course,
            grade=92,
            status=Enrollment.Status.REGISTERED,
        )
        Enrollment.objects.create(
            student=self.student,
            course=second_course,
            grade=85,
            status=Enrollment.Status.REGISTERED,
        )
        Exam.objects.create(
            course=self.course,
            exam_date=timezone.localdate() + timedelta(days=10),
            exam_time="09:00",
            location="Science Hall 101",
        )
        Exam.objects.create(
            course=second_course,
            exam_date=timezone.localdate() + timedelta(days=12),
            exam_time="13:00",
            location="Newton 202",
        )
        dropped_course = Course.objects.create(
            course_code="ART110",
            course_name="Art History",
            credit_hours=2,
            capacity=20,
        )
        Enrollment.objects.create(
            student=self.student,
            course=dropped_course,
            status=Enrollment.Status.DROPPED,
        )
        Exam.objects.create(
            course=dropped_course,
            exam_date=timezone.localdate() + timedelta(days=14),
            exam_time="15:00",
            location="Arts Hall 10",
        )

        grades_response = self.client.get(reverse("student_grades"))
        self.assertContains(grades_response, "Data Structures")
        self.assertContains(grades_response, "92.00")
        self.assertContains(grades_response, "3.70")
        self.assertContains(grades_response, "3.53 / 4.00")

        schedule_response = self.client.get(reverse("student_exam_schedule"))
        self.assertContains(schedule_response, "Data Structures")
        self.assertContains(schedule_response, "Science Hall 101")
        self.assertContains(schedule_response, "Linear Algebra")
        self.assertNotContains(schedule_response, "Art History")

    def test_grades_and_exam_schedule_show_empty_states(self):
        grades_response = self.client.get(reverse("student_grades"))
        self.assertContains(grades_response, "No grades are available yet.")
        self.assertNotContains(grades_response, "Cumulative GPA")

        schedule_response = self.client.get(reverse("student_exam_schedule"))
        self.assertContains(
            schedule_response,
            "No exam schedule is available for your registered courses.",
        )

    def test_announcements_are_loaded_from_database_newest_first(self):
        administrator = User.objects.create_user(
            user_id="ADMIN03",
            full_name="Portal Administrator",
            password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR,
            email="admin03@example.edu",
            first_login=False,
        )
        older = Announcement.objects.create(
            admin=administrator,
            title="Older notice",
            content="An older university update.",
        )
        newer = Announcement.objects.create(
            admin=administrator,
            title="Newer notice",
            content="A recent university update.",
        )
        Announcement.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - timedelta(days=1)
        )

        response = self.client.get(reverse("student_announcements"))

        self.assertContains(response, "Newer notice")
        self.assertContains(response, "Older notice")
        self.assertLess(
            response.content.index(b"Newer notice"),
            response.content.index(b"Older notice"),
        )

    def test_weekly_schedule_shows_registered_courses_only(self):
        Enrollment.objects.create(student=self.student, course=self.course)
        ClassSchedule.objects.create(
            course=self.course,
            weekday=ClassSchedule.Weekday.MONDAY,
            start_time="09:00",
            end_time="10:30",
            location="Harrison 204",
            instructor="Dr. Maya Patel",
        )
        dropped_course = Course.objects.create(
            course_code="ART110",
            course_name="Art History",
            credit_hours=2,
            capacity=20,
        )
        Enrollment.objects.create(
            student=self.student,
            course=dropped_course,
            status=Enrollment.Status.DROPPED,
        )
        ClassSchedule.objects.create(
            course=dropped_course,
            weekday=ClassSchedule.Weekday.TUESDAY,
            start_time="11:00",
            end_time="12:30",
            location="Arts Hall 10",
        )

        response = self.client.get(reverse("student_weekly_schedule"))

        self.assertContains(response, "CS201")
        self.assertContains(response, "Monday")
        self.assertContains(response, "Harrison 204")
        self.assertContains(response, "Dr. Maya Patel")
        self.assertNotContains(response, "Art History")


class StudentProfileViewTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            user_id="111111",
            full_name="Jordan Mitchell",
            password="TempPassword123!",
            first_login=False,
            phone="+1 (617) 555-0184",
        )
        session = self.client.session
        session["portal_user_id"] = self.student.user_id
        session["portal_role"] = User.Role.STUDENT
        session.save()

    def test_profile_displays_database_identity_phone_and_calculated_gpa(self):
        cs_course = Course.objects.create(
            course_code="CS101",
            course_name="Introduction to Computer Science",
            credit_hours=3,
            capacity=40,
        )
        math_course = Course.objects.create(
            course_code="MATH204",
            course_name="Discrete Mathematics",
            credit_hours=2,
            capacity=35,
        )
        Enrollment.objects.create(
            student=self.student,
            course=cs_course,
            grade=95,
            status=Enrollment.Status.PASSED,
        )
        Enrollment.objects.create(
            student=self.student,
            course=math_course,
            grade=88,
            status=Enrollment.Status.PASSED,
        )

        response = self.client.get(reverse("student_profile"))

        self.assertContains(response, "Jordan Mitchell")
        self.assertContains(response, "111111")
        self.assertContains(response, "+1 (617) 555-0184")
        self.assertContains(response, "3.72 / 4.00")
        self.assertNotContains(response, "202410284")

    def test_student_cannot_change_name_phone_email_or_year_through_profile(self):
        original = (self.student.full_name, self.student.phone, self.student.email)
        response = self.client.post(
            reverse("student_profile"),
            {
                "full_name": "Hacker Name",
                "phone": "01099999999",
                "email": "evil@example.com",
                "academic_year": "4",
                "address": "Somewhere",
            },
        )
        # Nothing but a picture is accepted, so the request is rejected.
        self.assertEqual(response.status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(
            (self.student.full_name, self.student.phone, self.student.email), original
        )
        self.assertEqual(self.student.address, "")
        self.assertIsNone(self.student.academic_year)

    def test_profile_page_has_no_editable_name_phone_or_email_fields(self):
        response = self.client.get(reverse("student_profile"))
        for field in ("full_name", "phone", "email"):
            self.assertNotContains(response, f'name="{field}"')
        self.assertContains(response, 'name="profile_picture"')


class SeedPortalUsersCommandTests(TestCase):
    def test_seed_command_creates_accounts_and_skips_them_on_repeat(self):
        output = StringIO()
        call_command("seed_portal_users", stdout=output)

        self.assertEqual(User.objects.count(), 12)
        student = User.objects.get(user_id="100231")
        self.assertEqual(student.email, "100231@edu.eg.com")
        self.assertTrue(student.first_login)
        self.assertTrue(student.phone)
        self.assertTrue(student.check_password(
            next(
                line.split("|")[-1].strip()
                for line in output.getvalue().splitlines()
                if line.startswith("100231 |")
            )
        ))
        self.assertIn("900001", output.getvalue())
        test_student = User.objects.get(user_id="111111")
        self.assertEqual(test_student.email, "111111@edu.eg.com")
        self.assertTrue(test_student.first_login)
        self.assertRegex(test_student.phone, r"^01[0125]\d{8}$")
        test_admin = User.objects.get(user_id="000000")
        self.assertEqual(test_admin.role, User.Role.ADMINISTRATOR)
        self.assertFalse(test_admin.first_login)

        original_hash = student.password_hash
        repeated_output = StringIO()
        call_command("seed_portal_users", stdout=repeated_output)

        self.assertEqual(User.objects.count(), 12)
        student.refresh_from_db()
        self.assertEqual(student.password_hash, original_hash)
        self.assertIn("were skipped", repeated_output.getvalue())
        self.assertIn("111111", repeated_output.getvalue())
        self.assertIn("000000", repeated_output.getvalue())

    def test_seed_backfills_missing_phone_without_overwriting_existing_phone(self):
        test_student = User.objects.create_user(
            user_id="111111",
            full_name="Test Student",
            password="TempPassword123!",
            first_login=True,
        )
        other_student = User.objects.create_user(
            user_id="100231",
            full_name="Ahmed Mohamed Hassan",
            password="TempPassword123!",
            phone="01012345678",
        )

        call_command("seed_portal_users", stdout=StringIO())

        test_student.refresh_from_db()
        other_student.refresh_from_db()
        self.assertRegex(test_student.phone, r"^01[0125]\d{8}$")
        self.assertEqual(other_student.phone, "01012345678")


class SeedDemoDataCommandTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            user_id="111111",
            full_name="Test Student",
            password="TempPassword123!",
            first_login=False,
        )
        self.administrator = User.objects.create_user(
            user_id="900001",
            full_name="Dr. Hany Fathy Mansour",
            password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR,
            email="admin-demo@example.edu",
            first_login=False,
            phone="01012345678",
            address="2 Al Tahrir Street, Cairo, Egypt",
        )
        self.existing_course = Course.objects.create(
            course_code="CS101",
            course_name="Existing Computer Science",
            credit_hours=3,
            capacity=40,
        )
        Enrollment.objects.create(
            student=self.student,
            course=self.existing_course,
            status=Enrollment.Status.REGISTERED,
        )

    @override_settings(DEBUG=True)
    def test_seed_populates_related_egyptian_demo_data_idempotently(self):
        original_student_name = self.student.full_name
        original_admin_phone = self.administrator.phone
        original_admin_address = self.administrator.address
        original_admin_password = self.administrator.password_hash

        call_command("seed_demo_data", stdout=StringIO())

        self.student.refresh_from_db()
        self.administrator.refresh_from_db()
        self.assertRegex(self.student.phone, r"^01[0125]\d{8}$")
        self.assertTrue(self.student.address.endswith(", Egypt"))
        self.assertEqual(self.student.full_name, original_student_name)
        self.assertEqual(self.administrator.phone, original_admin_phone)
        self.assertEqual(self.administrator.address, original_admin_address)
        self.assertEqual(self.administrator.password_hash, original_admin_password)
        self.assertTrue(
            ClassSchedule.objects.filter(course=self.existing_course).exists()
        )
        self.assertTrue(Exam.objects.filter(course=self.existing_course).exists())
        self.assertTrue(
            Enrollment.objects.filter(
                student=self.student,
                status=Enrollment.Status.REGISTERED,
            ).exists()
        )
        for enrollment in Enrollment.objects.filter(
            student=self.student,
            status=Enrollment.Status.REGISTERED,
        ):
            self.assertTrue(ClassSchedule.objects.filter(course=enrollment.course).exists())
            self.assertTrue(Exam.objects.filter(course=enrollment.course).exists())
        session = self.client.session
        session["portal_user_id"] = self.student.user_id
        session["portal_role"] = User.Role.STUDENT
        session.save()
        self.assertContains(
            self.client.get(reverse("student_weekly_schedule")),
            "EG-CS201",
        )
        self.assertContains(
            self.client.get(reverse("student_exam_schedule")),
            "EG-CS201",
        )

        for model in (
            PasswordOTP,
            Course,
            ClassSchedule,
            Enrollment,
            Attendance,
            Announcement,
            StudentRequest,
            Exam,
        ):
            self.assertGreater(model.objects.count(), 0, model.__name__)

        self.assertEqual(
            PasswordOTP.objects.filter(
                used=True,
                expires_at__lte=timezone.now(),
            ).count(),
            2,
        )
        for enrollment in Enrollment.objects.filter(student=self.student):
            if enrollment.status == Enrollment.Status.PASSED:
                self.assertGreaterEqual(enrollment.grade, 60)
            elif enrollment.status == Enrollment.Status.FAILED:
                self.assertLess(enrollment.grade, 60)
            else:
                self.assertIsNone(enrollment.grade)
        for course in Course.objects.filter(prerequisite_course__isnull=False):
            prerequisite_enrollment = Enrollment.objects.get(
                student=self.student,
                course=course.prerequisite_course,
            )
            self.assertEqual(
                prerequisite_enrollment.status,
                Enrollment.Status.PASSED,
            )
        for submission in StudentRequest.objects.filter(student=self.student):
            if submission.status == StudentRequest.Status.PENDING:
                self.assertIsNone(submission.reviewed_by)
                self.assertIsNone(submission.reviewed_at)
            else:
                self.assertEqual(
                    submission.reviewed_by.role,
                    User.Role.ADMINISTRATOR,
                )
                self.assertIsNotNone(submission.reviewed_at)

        counts = tuple(
            model.objects.count()
            for model in (
                User,
                PasswordOTP,
                Course,
                ClassSchedule,
                Enrollment,
                Attendance,
                Announcement,
                StudentRequest,
                Exam,
            )
        )
        call_command("seed_demo_data", stdout=StringIO())
        self.assertEqual(
            tuple(
                model.objects.count()
                for model in (
                    User,
                    PasswordOTP,
                    Course,
                    ClassSchedule,
                    Enrollment,
                    Attendance,
                    Announcement,
                    StudentRequest,
                    Exam,
                )
            ),
            counts,
        )

    @override_settings(DEBUG=False)
    def test_seed_command_refuses_to_run_outside_debug_mode(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo_data", stdout=StringIO())


class AdministratorWorkflowTests(TestCase):
    """The administrator side and the student side share one database."""

    def setUp(self):
        self.admin = User.objects.create_user(
            user_id="900001",
            full_name="Dr. Hany Fathy",
            password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR,
            email="hany@example.edu",
        )
        self.student = User.objects.create_user(
            user_id="100231",
            full_name="Ahmed Hassan",
            password="StudentPassword123!",
            first_login=False,
            phone="01012345678",
        )
        self.student_client = self.client_class()
        self.admin_client = self.client_class()
        self._sign_in(self.admin_client, self.admin)
        self._sign_in(self.student_client, self.student)

    def _sign_in(self, client, user):
        session = client.session
        session["portal_user_id"] = user.user_id
        session["portal_role"] = user.role
        session.save()

    def _course(self, code="CS101", credits=3, **extra):
        return Course.objects.create(
            course_code=code, course_name=f"Course {code}", credit_hours=credits,
            capacity=extra.pop("capacity", 30), **extra
        )

    # --- role isolation -------------------------------------------------
    def test_admin_pages_require_an_administrator_session(self):
        for name in (
            "administrator_home", "admin_requests", "admin_announcements",
            "admin_courses", "admin_students", "admin_grades", "admin_attendance",
            "admin_course_add", "admin_student_add",
        ):
            with self.subTest(page=name):
                anonymous = self.client_class().get(reverse(name))
                self.assertRedirects(anonymous, reverse("administrator_login"))
                as_student = self.student_client.get(reverse(name))
                self.assertRedirects(as_student, reverse("administrator_login"))

    def test_student_pages_reject_an_administrator_session(self):
        for name in ("student_home", "student_grades", "student_announcements", "student_request"):
            with self.subTest(page=name):
                self.assertRedirects(
                    self.admin_client.get(reverse(name)), reverse("student_login")
                )

    def test_admin_actions_cannot_be_posted_by_students(self):
        response = self.student_client.post(
            reverse("admin_announcements"), {"title": "Hack", "content": "Nope"}
        )
        self.assertRedirects(response, reverse("administrator_login"))
        self.assertEqual(Announcement.objects.count(), 0)

    def test_every_admin_page_renders(self):
        course = self._course()
        for name in (
            "administrator_home", "admin_requests", "admin_announcements",
            "admin_courses", "admin_course_add", "admin_students", "admin_student_add",
            "admin_grades", "admin_attendance",
        ):
            with self.subTest(page=name):
                self.assertEqual(self.admin_client.get(reverse(name)).status_code, 200)
        self.assertEqual(
            self.admin_client.get(reverse("admin_course_edit", args=[course.pk])).status_code, 200
        )
        self.assertEqual(
            self.admin_client.get(reverse("admin_course_delete", args=[course.pk])).status_code, 200
        )
        self.assertEqual(
            self.admin_client.get(reverse("admin_student_edit", args=[self.student.user_id])).status_code, 200
        )

    # --- announcements ----------------------------------------------------
    def test_announcement_add_edit_delete_is_reflected_for_students(self):
        response = self.admin_client.post(
            reverse("admin_announcements"),
            {"title": "Registration opens", "content": "Starts Sunday."},
        )
        self.assertRedirects(response, reverse("admin_announcements"))
        announcement = Announcement.objects.get()
        self.assertEqual(announcement.admin, self.admin)
        self.assertContains(
            self.student_client.get(reverse("student_announcements")), "Registration opens"
        )

        self.admin_client.post(
            reverse("admin_announcement_edit", args=[announcement.pk]),
            {"title": "Registration moved", "content": "Starts Monday."},
        )
        page = self.student_client.get(reverse("student_announcements"))
        self.assertContains(page, "Registration moved")
        self.assertContains(page, "Starts Monday.")
        self.assertNotContains(page, "Registration opens")
        self.assertEqual(Announcement.objects.count(), 1)

        self.admin_client.post(reverse("admin_announcement_delete", args=[announcement.pk]))
        page = self.student_client.get(reverse("student_announcements"))
        self.assertNotContains(page, "Registration moved")
        self.assertContains(page, "No announcements have been posted yet.")

    def test_blank_announcement_is_rejected(self):
        response = self.admin_client.post(
            reverse("admin_announcements"), {"title": "   ", "content": "   "}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Announcement.objects.count(), 0)

    # --- courses ----------------------------------------------------------
    def test_course_add_with_meeting_and_exam_reaches_registered_students(self):
        response = self.admin_client.post(
            reverse("admin_course_add"),
            {
                "course_code": "cs305", "course_name": "Databases", "credit_hours": 3,
                "capacity": 25, "prerequisite_course": "",
                "weekday": 1, "start_time": "10:00", "end_time": "11:30",
                "location": "Hall 4", "instructor": "Dr. Mariam",
                "exam_date": "2027-01-20", "exam_time": "09:00", "exam_location": "Exam Hall 2",
            },
        )
        self.assertRedirects(response, reverse("admin_courses"))
        course = Course.objects.get(course_code="CS305")
        self.assertEqual(course.class_schedules.count(), 1)
        self.assertEqual(course.exams.count(), 1)

        # Not visible until the student is registered.
        self.assertNotContains(self.student_client.get(reverse("student_weekly_schedule")), "CS305")
        self.admin_client.post(
            reverse("admin_student_edit", args=[self.student.user_id]),
            {"action": "enrollments", "courses": [course.pk]},
        )
        self.assertContains(self.student_client.get(reverse("student_weekly_schedule")), "Hall 4")
        self.assertContains(self.student_client.get(reverse("student_exam_schedule")), "Exam Hall 2")

    def test_course_edit_is_reflected_for_students_and_validates_input(self):
        course = self._course("CS101")
        Enrollment.objects.create(student=self.student, course=course, grade=Decimal("90"),
                                  status=Enrollment.Status.PASSED)
        payload = {
            "course_code": "CS101", "course_name": "Intro to Computing", "credit_hours": 4,
            "capacity": 30, "prerequisite_course": "",
        }
        self.admin_client.post(reverse("admin_course_edit", args=[course.pk]), payload)
        self.assertContains(self.student_client.get(reverse("student_grades")), "Intro to Computing")

        bad = self.admin_client.post(
            reverse("admin_course_edit", args=[course.pk]), {**payload, "credit_hours": 9}
        )
        self.assertEqual(bad.status_code, 200)
        course.refresh_from_db()
        self.assertEqual(course.credit_hours, 4)

        self._course("CS999")
        clash = self.admin_client.post(
            reverse("admin_course_edit", args=[course.pk]), {**payload, "course_code": "cs999"}
        )
        self.assertContains(clash, "already exists")

    def test_course_cannot_be_its_own_prerequisite_or_below_enrolled_capacity(self):
        first = self._course("CS101")
        second = self._course("CS201", prerequisite_course=first)
        base = {"course_code": "CS101", "course_name": "X", "credit_hours": 3,
                "capacity": 30, "prerequisite_course": second.pk}
        response = self.admin_client.post(reverse("admin_course_edit", args=[first.pk]), base)
        self.assertContains(response, "cannot depend on itself")
        Enrollment.objects.create(student=self.student, course=first)
        response = self.admin_client.post(
            reverse("admin_course_edit", args=[first.pk]),
            {**base, "prerequisite_course": "", "capacity": 0},
        )
        self.assertEqual(response.status_code, 200)

    def test_course_delete_requires_confirmation_and_cascades(self):
        course = self._course("CS101")
        dependent = self._course("CS201", prerequisite_course=course)
        enrollment = Enrollment.objects.create(
            student=self.student, course=course, grade=Decimal("85"),
            status=Enrollment.Status.PASSED,
        )
        Attendance.objects.create(enrollment=enrollment, date="2026-09-01", status="Present")
        ClassSchedule.objects.create(course=course, weekday=0, start_time="09:00",
                                     end_time="10:00", location="A")

        page = self.admin_client.get(reverse("admin_course_delete", args=[course.pk]))
        self.assertContains(page, "Delete this course?")
        self.assertTrue(Course.objects.filter(pk=course.pk).exists())

        self.admin_client.post(reverse("admin_course_delete", args=[course.pk]))
        self.assertFalse(Course.objects.filter(pk=course.pk).exists())
        self.assertEqual(Enrollment.objects.count(), 0)
        self.assertEqual(Attendance.objects.count(), 0)
        self.assertEqual(ClassSchedule.objects.count(), 0)
        dependent.refresh_from_db()
        self.assertIsNone(dependent.prerequisite_course)
        self.assertContains(self.student_client.get(reverse("student_grades")), "No grades are available yet.")

    # --- student accounts -------------------------------------------------
    def test_created_student_can_sign_in_and_must_change_password(self):
        response = self.admin_client.post(
            reverse("admin_student_add"),
            {"user_id": "200500", "full_name": "Mariam Ibrahim", "phone": "01155550000",
             "academic_year": "2", "address": "Maadi, Cairo"},
        )
        self.assertEqual(response.status_code, 200)
        password = response.context["password"]
        student = User.objects.get(user_id="200500")
        self.assertTrue(student.first_login)
        self.assertEqual(student.email, "200500@edu.eg.com")

        client = self.client_class()
        response = client.post(
            reverse("student_login"), {"university_id": "200500", "password": password}
        )
        self.assertRedirects(response, reverse("student_first_login"))
        self.assertRedirects(client.get(reverse("student_home")), reverse("student_first_login"))
        response = client.post(
            reverse("student_first_login"),
            {"new_password": "Brand#NewPass9", "confirm_password": "Brand#NewPass9"},
        )
        self.assertRedirects(response, reverse("student_home"), fetch_redirect_response=False)
        self.assertContains(client.get(reverse("student_home")), "Your password has been updated.")

        again = self.client_class()
        self.assertRedirects(
            again.post(reverse("student_login"),
                       {"university_id": "200500", "password": "Brand#NewPass9"}),
            reverse("student_home"),
        )
        self.assertEqual(
            self.client_class().post(
                reverse("student_login"), {"university_id": "200500", "password": password}
            ).status_code, 200,
        )

    def test_duplicate_or_invalid_student_ids_are_rejected(self):
        for user_id in ("100231", "900001", "ab", "12"):
            with self.subTest(user_id=user_id):
                response = self.admin_client.post(
                    reverse("admin_student_add"), {"user_id": user_id, "full_name": "X Y"}
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("user_id", response.context["form"].errors)
        self.assertEqual(User.objects.filter(role=User.Role.STUDENT).count(), 1)

    def test_student_info_edit_is_reflected_on_the_student_profile(self):
        self.admin_client.post(
            reverse("admin_student_edit", args=[self.student.user_id]),
            {"action": "info", "full_name": "Ahmed M. Hassan", "phone": "01299998888",
             "academic_year": "3", "address": "6th of October, Giza"},
        )
        page = self.student_client.get(reverse("student_profile"))
        self.assertContains(page, "Ahmed M. Hassan")
        self.assertContains(page, "01299998888")
        self.assertContains(page, "6th of October, Giza")
        self.assertContains(page, "100231@edu.eg.com")

        bad = self.admin_client.post(
            reverse("admin_student_edit", args=[self.student.user_id]),
            {"action": "info", "full_name": "Ahmed", "phone": "abc", "academic_year": "3",
             "address": ""},
        )
        self.assertContains(bad, "valid phone number")
        self.student.refresh_from_db()
        self.assertEqual(self.student.phone, "01299998888")

    def test_student_cannot_edit_their_phone_only_the_admin_can(self):
        self.student_client.post(
            reverse("student_profile"), {"full_name": "Ahmed Hassan", "phone": "01000000000"}
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.phone, "01012345678")

    def test_enrollment_enforces_prerequisite_capacity_and_drop(self):
        base = self._course("CS101", capacity=1)
        advanced = self._course("CS201", prerequisite_course=base)
        url = reverse("admin_student_edit", args=[self.student.user_id])

        response = self.admin_client.post(url, {"action": "enrollments", "courses": [advanced.pk]})
        self.assertContains(response, "requires CS101 to be passed first")
        self.assertFalse(Enrollment.objects.exists())

        other = User.objects.create_user(user_id="100232", full_name="Other Student", password="x1Y#abcdef")
        Enrollment.objects.create(student=other, course=base)
        response = self.admin_client.post(url, {"action": "enrollments", "courses": [base.pk]})
        self.assertContains(response, "CS101 is full.")

        Enrollment.objects.filter(student=other).delete()
        self.admin_client.post(url, {"action": "enrollments", "courses": [base.pk]})
        self.assertEqual(Enrollment.objects.get(student=self.student).status, "Registered")
        self.admin_client.post(url, {"action": "enrollments"})
        self.assertEqual(Enrollment.objects.get(student=self.student).status, "Dropped")

    # --- grades, pass/fail and GPA ------------------------------------------
    def test_grade_entry_updates_status_gpa_and_student_transcript(self):
        cs = self._course("CS101", credits=3)
        ma = self._course("MA101", credits=1)
        cs_enrollment = Enrollment.objects.create(student=self.student, course=cs)
        ma_enrollment = Enrollment.objects.create(student=self.student, course=ma)
        url = reverse("admin_grades")

        self.assertContains(self.admin_client.get(f"{url}?student={self.student.user_id}"), "CS101")
        page = self.admin_client.get(f"{url}?student={self.student.user_id}&enrollment={cs_enrollment.pk}")
        self.assertContains(page, "Update grade")

        self.admin_client.post(
            f"{url}?student={self.student.user_id}&enrollment={cs_enrollment.pk}", {"grade": "95"}
        )
        self.admin_client.post(
            f"{url}?student={self.student.user_id}&enrollment={ma_enrollment.pk}", {"grade": "50"}
        )
        cs_enrollment.refresh_from_db()
        ma_enrollment.refresh_from_db()
        self.assertEqual(cs_enrollment.status, "Passed")
        self.assertEqual(ma_enrollment.status, "Failed")

        page = self.student_client.get(reverse("student_grades"))
        self.assertContains(page, "Pass")
        self.assertContains(page, "Fail")
        self.assertEqual(page.context["gpa"], Decimal("3.00"))  # (4.0*3 + 0*1) / 4
        self.assertContains(self.student_client.get(reverse("student_profile")), "3.00 / 4.00")

        # Re-grading flips the result and the GPA follows.
        self.admin_client.post(
            f"{url}?student={self.student.user_id}&enrollment={ma_enrollment.pk}", {"grade": "93"}
        )
        ma_enrollment.refresh_from_db()
        self.assertEqual(ma_enrollment.status, "Passed")
        self.assertEqual(self.student_client.get(reverse("student_grades")).context["gpa"], Decimal("4.00"))

    def test_invalid_grades_are_rejected_and_nothing_is_saved(self):
        enrollment = Enrollment.objects.create(student=self.student, course=self._course())
        url = f"{reverse('admin_grades')}?student={self.student.user_id}&enrollment={enrollment.pk}"
        for value in ("101", "-1", "abc", ""):
            with self.subTest(value=value):
                response = self.admin_client.post(url, {"grade": value})
                self.assertEqual(response.status_code, 200)
        enrollment.refresh_from_db()
        self.assertIsNone(enrollment.grade)
        self.assertEqual(enrollment.status, "Registered")

    def test_grade_entry_cannot_target_another_students_or_dropped_enrollment(self):
        other = User.objects.create_user(user_id="100232", full_name="Other", password="x1Y#abcdef")
        course = self._course()
        foreign = Enrollment.objects.create(student=other, course=course)
        dropped = Enrollment.objects.create(
            student=self.student, course=self._course("CS102"), status=Enrollment.Status.DROPPED
        )
        base = reverse("admin_grades")
        self.assertEqual(
            self.admin_client.post(f"{base}?student={self.student.user_id}&enrollment={foreign.pk}", {"grade": "80"}).status_code, 404)
        self.assertEqual(
            self.admin_client.post(f"{base}?student={self.student.user_id}&enrollment={dropped.pk}", {"grade": "80"}).status_code, 404)
        self.assertEqual(
            self.admin_client.get(f"{base}?student={self.admin.user_id}").status_code, 404)

    # --- attendance -----------------------------------------------------------
    def test_attendance_is_saved_for_the_selected_students_enrollment_and_updates(self):
        enrollment = Enrollment.objects.create(student=self.student, course=self._course())
        url = f"{reverse('admin_attendance')}?student={self.student.user_id}&enrollment={enrollment.pk}"
        self.admin_client.post(url, {"date": "2026-12-01", "status": "Absent"})
        record = Attendance.objects.get()
        self.assertEqual(record.enrollment, enrollment)
        self.assertEqual(record.status, "Absent")

        self.admin_client.post(url, {"date": "2026-12-01", "status": "Late"})
        self.assertEqual(Attendance.objects.count(), 1)
        self.assertEqual(Attendance.objects.get().status, "Late")
        self.assertContains(self.admin_client.get(url), "December 1, 2026")

        for bad in ({"date": "2999-01-01", "status": "Present"},
                    {"date": "2026-12-02", "status": "Sleeping"}):
            self.assertEqual(self.admin_client.post(url, bad).status_code, 200)
        self.assertEqual(Attendance.objects.count(), 1)

    # --- requests ---------------------------------------------------------------
    def test_request_decisions_are_saved_and_visible_to_the_student(self):
        self.student_client.post(
            reverse("student_request"),
            {"request_type": "Request", "subject": "Transcript copy", "details": "Need one."},
        )
        submission = StudentRequest.objects.get()
        self.assertContains(self.admin_client.get(reverse("admin_requests")), "Transcript copy")
        self.assertContains(self.student_client.get(reverse("student_request")), "Pending")

        response = self.admin_client.post(
            reverse("admin_request_decide", args=[submission.pk]), {"decision": "approve"}
        )
        self.assertRedirects(
            response, f"{reverse('admin_requests')}?selected={submission.pk}"
        )
        submission.refresh_from_db()
        self.assertEqual(submission.status, "Approved")
        self.assertEqual(submission.reviewed_by, self.admin)
        self.assertIsNotNone(submission.reviewed_at)
        self.assertContains(self.student_client.get(reverse("student_request")), "Approved")

        self.admin_client.post(
            reverse("admin_request_decide", args=[submission.pk]), {"decision": "reject"}
        )
        submission.refresh_from_db()
        self.assertEqual(submission.status, "Rejected")

        self.admin_client.post(
            reverse("admin_request_decide", args=[submission.pk]), {"decision": "maybe"}
        )
        submission.refresh_from_db()
        self.assertEqual(submission.status, "Rejected")

    def test_decision_endpoint_requires_post(self):
        submission = StudentRequest.objects.create(
            student=self.student, subject="S", details="D"
        )
        self.assertEqual(
            self.admin_client.get(reverse("admin_request_decide", args=[submission.pk])).status_code, 405
        )

    def test_student_only_sees_their_own_submissions(self):
        other = User.objects.create_user(user_id="100232", full_name="Other", password="x1Y#abcdef")
        StudentRequest.objects.create(student=other, subject="Private subject", details="D")
        self.assertNotContains(self.student_client.get(reverse("student_request")), "Private subject")


class AdministratorPasswordTests(TestCase):
    def test_admin_login_and_authenticated_password_change_persist(self):
        admin = User.objects.create_user(
            user_id="900002", full_name="Dalia", password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR, email="dalia@example.edu",
        )
        response = self.client.post(
            reverse("administrator_login"), {"admin_id": "900002", "password": "AdminPassword123!"}
        )
        self.assertRedirects(response, reverse("administrator_home"))
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.client.post(reverse("authenticated_password_change"))
            code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        self.client.post(reverse("verify_password_otp"), {"otp": code})
        response = self.client.post(
            reverse("reset_student_password"),
            {"new_password": "Changed#Admin42", "confirm_password": "Changed#Admin42"},
        )
        self.assertRedirects(response, reverse("administrator_home"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("administrator_home")), "Your password has been updated.")
        admin.refresh_from_db()
        self.assertTrue(admin.check_password("Changed#Admin42"))
        fresh = self.client_class()
        self.assertEqual(
            fresh.post(reverse("administrator_login"),
                       {"admin_id": "900002", "password": "AdminPassword123!"}).status_code, 200)
        self.assertRedirects(
            fresh.post(reverse("administrator_login"),
                       {"admin_id": "900002", "password": "Changed#Admin42"}),
            reverse("administrator_home"),
        )


class GradeRuleTests(TestCase):
    def test_pass_mark_and_result_helpers(self):
        self.assertEqual(Enrollment.result_for(Decimal("59.99")), Enrollment.Status.FAILED)
        self.assertEqual(Enrollment.result_for(Decimal("60")), Enrollment.Status.PASSED)
        self.assertIsNone(Enrollment.result_for(None))


# ==========================================================================
# Student profile, course registration, timetable, exams, GPA and OTP email
# ==========================================================================
import shutil
import tempfile
from datetime import date, time
from io import BytesIO
from smtplib import SMTPException
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from .models import CourseOffering
from .services import calculate_gpa, register_student, RegistrationError, student_gpa

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="portal-test-media-")


def _image_bytes(fmt="PNG", size=(40, 40)):
    buffer = BytesIO()
    Image.new("RGB", size, "navy").save(buffer, fmt)
    return buffer.getvalue()


class PortalTestBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            user_id="900001", full_name="Dr. Hany Fathy", password="AdminPassword123!",
            role=User.Role.ADMINISTRATOR, email="hany@example.edu",
        )
        self.student = self._student("100231", "Ahmed Hassan", year=1)
        self.admin_client = self.client_class()
        self.student_client = self.client_class()
        self._sign_in(self.admin_client, self.admin)
        self._sign_in(self.student_client, self.student)

    def _student(self, user_id, name, year=1):
        return User.objects.create_user(
            user_id=user_id, full_name=name, password="StudentPassword123!",
            first_login=False, phone="01012345678", academic_year=year,
        )

    def _sign_in(self, client, user):
        session = client.session
        session["portal_user_id"] = user.user_id
        session["portal_role"] = user.role
        session.save()

    def _course(self, code="CS101", credits=3, years=(1,), capacity=30, **extra):
        course = Course.objects.create(
            course_code=code, course_name=f"Course {code}", credit_hours=credits,
            capacity=capacity, **extra,
        )
        for year in years:
            CourseOffering.objects.create(course=course, academic_year=year)
        return course

    def _meeting(self, course, weekday=0, start=time(9), end=time(11), room="A1", instructor=""):
        return ClassSchedule.objects.create(
            course=course, weekday=weekday, start_time=start, end_time=end,
            location=room, instructor=instructor,
        )


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class StudentProfileRestrictionTests(PortalTestBase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)

    def _upload(self, content, name="me.png", content_type="image/png"):
        return self.student_client.post(
            reverse("student_profile"),
            {"profile_picture": SimpleUploadedFile(name, content, content_type)},
        )

    def test_student_can_upload_replace_and_remove_profile_picture(self):
        response = self._upload(_image_bytes("PNG"))
        self.assertRedirects(response, reverse("student_profile"))
        self.student.refresh_from_db()
        first = self.student.profile_picture.name
        self.assertTrue(first.startswith("profile_pictures/100231/"))
        self.assertTrue(self.student.profile_picture.storage.exists(first))
        self.assertContains(self.student_client.get(reverse("student_profile")), first)

        self._upload(_image_bytes("JPEG"), "photo.jpg", "image/jpeg")
        self.student.refresh_from_db()
        second = self.student.profile_picture.name
        self.assertNotEqual(first, second)
        self.assertFalse(self.student.profile_picture.storage.exists(first))

        self.student_client.post(reverse("student_profile"), {"action": "remove_picture"})
        self.student.refresh_from_db()
        self.assertFalse(self.student.profile_picture)

    def test_non_images_and_oversized_files_are_rejected(self):
        response = self._upload(b"<script>alert(1)</script>", "evil.png")
        self.assertContains(response, "valid JPEG, PNG or WebP")
        response = self._upload(_image_bytes("GIF"), "anim.gif", "image/gif")
        self.assertContains(response, "valid JPEG, PNG or WebP")
        big = _image_bytes("PNG") + b"0" * (2 * 1024 * 1024)
        response = self._upload(big)
        self.assertContains(response, "2 MB or smaller")
        self.student.refresh_from_db()
        self.assertFalse(self.student.profile_picture)

    def test_name_email_and_phone_are_fixed_for_students(self):
        before = User.objects.get(pk=self.student.pk)
        self.student_client.post(
            reverse("student_profile"),
            {
                "full_name": "New Name", "phone": "01111111111", "email": "x@y.com",
                "profile_picture": SimpleUploadedFile("a.png", _image_bytes(), "image/png"),
            },
        )
        after = User.objects.get(pk=self.student.pk)
        self.assertEqual((after.full_name, after.phone, after.email),
                         (before.full_name, before.phone, before.email))
        self.assertEqual(after.email, "100231@edu.eg.com")

    def test_email_cannot_be_anything_but_the_generated_address(self):
        self.student.email = "other@example.com"
        with self.assertRaises(ValidationError):
            self.student.full_clean()

    def test_admin_can_change_name_phone_and_year_and_student_sees_it(self):
        response = self.admin_client.post(
            reverse("admin_student_edit", args=[self.student.user_id]),
            {"action": "info", "full_name": "Ahmed M. Hassan", "phone": "01299998888",
             "academic_year": "2", "address": "Giza"},
        )
        self.assertRedirects(response, reverse("admin_student_edit", args=[self.student.user_id]))
        page = self.student_client.get(reverse("student_profile"))
        for expected in ("Ahmed M. Hassan", "01299998888", "Year 2"):
            self.assertContains(page, expected)

    def test_student_session_cannot_use_admin_edit(self):
        response = self.student_client.post(
            reverse("admin_student_edit", args=[self.student.user_id]),
            {"action": "info", "full_name": "Hacked", "phone": "01", "academic_year": "1"},
        )
        self.assertRedirects(response, reverse("administrator_login"))
        self.student.refresh_from_db()
        self.assertEqual(self.student.full_name, "Ahmed Hassan")

    def test_admin_requires_academic_year_for_students(self):
        response = self.admin_client.post(
            reverse("admin_student_add"), {"user_id": "300300", "full_name": "No Year"}
        )
        self.assertIn("academic_year", response.context["form"].errors)
        self.assertFalse(User.objects.filter(user_id="300300").exists())


class CourseRegistrationTests(PortalTestBase):
    def _register(self, course, client=None):
        return (client or self.student_client).post(
            reverse("student_courses"), {"course": course.pk}, follow=True
        )

    def test_student_only_sees_courses_for_their_academic_year(self):
        mine = self._course("CS101", years=(1,))
        both = self._course("MA101", years=(1, 2))
        other = self._course("CS301", years=(3,))
        unassigned = self._course("XX999", years=())
        page = self.student_client.get(reverse("student_courses"))
        self.assertContains(page, "CS101")
        self.assertContains(page, "MA101")
        self.assertNotContains(page, "CS301")
        self.assertNotContains(page, "XX999")

        year3 = self._student("100300", "Year Three", year=3)
        client = self.client_class()
        self._sign_in(client, year3)
        page = client.get(reverse("student_courses"))
        self.assertContains(page, "CS301")
        self.assertNotContains(page, "CS101")

    def test_student_can_register_and_drop_an_available_course(self):
        course = self._course("CS101")
        response = self._register(course)
        self.assertContains(response, "You are now registered for CS101")
        enrollment = Enrollment.objects.get(student=self.student, course=course)
        self.assertEqual(enrollment.status, Enrollment.Status.REGISTERED)
        self.assertContains(self._register(course), "already registered")

        response = self.student_client.post(
            reverse("student_courses"),
            {"action": "drop", "enrollment": enrollment.pk}, follow=True,
        )
        self.assertContains(response, "You dropped CS101")
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, Enrollment.Status.DROPPED)
        self.assertContains(self._register(course), "You are now registered for CS101")
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, Enrollment.Status.REGISTERED)

    def test_posting_a_course_from_another_year_is_rejected_by_the_server(self):
        hidden = self._course("CS301", years=(3,))
        response = self._register(hidden)
        self.assertContains(response, "not available for your academic year")
        self.assertFalse(Enrollment.objects.exists())
        for bad in ("abc", "99999", ""):
            self.student_client.post(reverse("student_courses"), {"course": bad})
        self.assertFalse(Enrollment.objects.exists())

    def test_prerequisite_capacity_and_time_clash_are_enforced(self):
        base = self._course("CS101")
        advanced = self._course("CS201", prerequisite_course=base)
        self.assertContains(self._register(advanced), "requires CS101 to be passed first")
        Enrollment.objects.create(
            student=self.student, course=base, grade=80, status=Enrollment.Status.PASSED
        )
        self.assertContains(self._register(advanced), "You are now registered for CS201")

        full = self._course("PH101", capacity=1)
        Enrollment.objects.create(student=self._student("100400", "Other One"), course=full)
        self.assertContains(self._register(full), "PH101 is full")

        first = self._course("EN101")
        second = self._course("EN102")
        self._meeting(first, weekday=1, start=time(9), end=time(11))
        self._meeting(second, weekday=1, start=time(10), end=time(12), room="B2")
        self._register(first)
        self.assertContains(self._register(second), "meets at the same time as EN101")
        later = self._course("EN103")
        self._meeting(later, weekday=1, start=time(11), end=time(13), room="B3")
        self.assertContains(self._register(later), "You are now registered for EN103")

    def test_completed_courses_cannot_be_registered_again_or_dropped(self):
        passed = self._course("CS101")
        Enrollment.objects.create(student=self.student, course=passed, grade=70,
                                  status=Enrollment.Status.PASSED)
        self.assertContains(self._register(passed), "already passed")
        enrollment = Enrollment.objects.get()
        response = self.student_client.post(
            reverse("student_courses"), {"action": "drop", "enrollment": enrollment.pk}, follow=True
        )
        self.assertContains(response, "cannot be dropped")

    def test_student_cannot_drop_someone_elses_registration(self):
        course = self._course("CS101")
        other = self._student("100500", "Other Student")
        theirs = Enrollment.objects.create(student=other, course=course)
        self.student_client.post(reverse("student_courses"), {"action": "drop", "enrollment": theirs.pk})
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, Enrollment.Status.REGISTERED)

    def test_student_without_academic_year_cannot_register(self):
        course = self._course("CS101")
        self.student.academic_year = None
        self.student.save(update_fields=["academic_year"])
        with self.assertRaises(RegistrationError):
            register_student(self.student, course.pk)
        page = self.student_client.get(reverse("student_courses"))
        self.assertContains(page, "academic year has not been set")

    def test_registration_requires_a_student_session(self):
        course = self._course("CS101")
        for client in (self.client_class(), self.admin_client):
            response = client.post(reverse("student_courses"), {"course": course.pk})
            self.assertRedirects(response, reverse("student_login"))
        self.assertFalse(Enrollment.objects.exists())


class AdminAcademicScheduleTests(PortalTestBase):
    def test_admin_assigns_courses_to_each_year_and_students_see_them(self):
        course = self._course("CS101", years=())
        self.assertNotContains(self.student_client.get(reverse("student_courses")), "CS101")

        response = self.admin_client.post(
            reverse("admin_offerings"), {"year": "1", "courses": [course.pk]}
        )
        self.assertRedirects(response, f"{reverse('admin_offerings')}?year=1")
        self.assertTrue(CourseOffering.objects.filter(course=course, academic_year=1).exists())
        self.assertContains(self.student_client.get(reverse("student_courses")), "CS101")

        self.admin_client.post(reverse("admin_offerings"), {"year": "1"})
        self.assertFalse(CourseOffering.objects.exists())
        self.assertNotContains(self.student_client.get(reverse("student_courses")), "CS101")

    def test_offering_pages_are_admin_only_and_validate_the_year(self):
        for name in ("admin_offerings", "admin_timetable", "admin_exams",
                     "admin_timetable_add", "admin_exam_add"):
            self.assertRedirects(self.student_client.get(reverse(name)), reverse("administrator_login"))
            self.assertRedirects(self.client_class().get(reverse(name)), reverse("administrator_login"))
        course = self._course("CS101", years=())
        self.admin_client.post(reverse("admin_offerings"), {"year": "99", "courses": [course.pk]})
        self.admin_client.post(reverse("admin_offerings"), {"year": "x", "courses": [course.pk]})
        self.assertFalse(CourseOffering.objects.exists())
        self.assertContains(self.admin_client.get(reverse("admin_offerings") + "?year=2"), "Year 2 courses")

    def test_student_cannot_post_admin_schedule_changes(self):
        course = self._course("CS101")
        data = {"course": course.pk, "weekday": 0, "start_time": "09:00",
                "end_time": "10:00", "location": "A1", "instructor": ""}
        self.student_client.post(reverse("admin_timetable_add"), data)
        self.student_client.post(reverse("admin_offerings"), {"year": "1"})
        self.student_client.post(
            reverse("admin_exam_add"),
            {"course": course.pk, "exam_date": "2030-01-10", "exam_time": "09:00", "location": "H1"},
        )
        self.assertFalse(ClassSchedule.objects.exists())
        self.assertFalse(Exam.objects.exists())
        self.assertTrue(CourseOffering.objects.exists())

    def test_timetable_created_by_admin_appears_for_registered_students_only(self):
        course = self._course("CS101")
        Enrollment.objects.create(student=self.student, course=course)
        outsider = self._student("100600", "Not Enrolled")
        outsider_client = self.client_class()
        self._sign_in(outsider_client, outsider)

        response = self.admin_client.post(
            reverse("admin_timetable_add"),
            {"course": course.pk, "weekday": 2, "start_time": "10:00", "end_time": "12:00",
             "location": "Hall 7", "instructor": "Dr. Mona"},
        )
        self.assertRedirects(response, reverse("admin_timetable"))
        page = self.student_client.get(reverse("student_weekly_schedule"))
        for expected in ("CS101", "Wednesday", "Hall 7", "Dr. Mona", "10:00 AM"):
            self.assertContains(page, expected)
        self.assertNotContains(outsider_client.get(reverse("student_weekly_schedule")), "Hall 7")

        meeting = ClassSchedule.objects.get()
        self.admin_client.post(
            reverse("admin_timetable_edit", args=[meeting.pk]),
            {"course": course.pk, "weekday": 3, "start_time": "13:00", "end_time": "15:00",
             "location": "Hall 9", "instructor": "Dr. Mona"},
        )
        page = self.student_client.get(reverse("student_weekly_schedule"))
        self.assertContains(page, "Thursday")
        self.assertNotContains(page, "Hall 7")

        self.admin_client.post(reverse("admin_timetable_delete", args=[meeting.pk]))
        self.assertFalse(ClassSchedule.objects.exists())
        self.assertNotContains(self.student_client.get(reverse("student_weekly_schedule")), "Hall 9")

    def test_timetable_rejects_bad_times_and_room_or_instructor_clashes(self):
        a, b = self._course("CS101"), self._course("CS102")
        self._meeting(a, weekday=0, start=time(9), end=time(11), room="A1", instructor="Dr. Mona")
        url = reverse("admin_timetable_add")

        def post(**over):
            data = {"course": b.pk, "weekday": 0, "start_time": "10:00", "end_time": "12:00",
                    "location": "B2", "instructor": "Dr. Other"}
            data.update(over)
            return self.admin_client.post(url, data)

        self.assertContains(post(start_time="12:00", end_time="10:00"), "must end after")
        self.assertContains(post(location="a1"), "Room A1 is already used")
        self.assertContains(post(instructor="dr. mona"), "already teaches CS101")
        self.assertEqual(ClassSchedule.objects.count(), 1)
        self.assertRedirects(post(start_time="11:00", end_time="12:00", location="A1"),
                             reverse("admin_timetable"))
        self.assertEqual(ClassSchedule.objects.count(), 2)

    def test_exam_schedule_is_managed_by_admin_and_shown_to_registered_students(self):
        course = self._course("CS101")
        other = self._course("CS102")
        Enrollment.objects.create(student=self.student, course=course)
        response = self.admin_client.post(
            reverse("admin_exam_add"),
            {"course": course.pk, "exam_date": "2030-01-10", "exam_time": "09:30", "location": "Hall A"},
        )
        self.assertRedirects(response, reverse("admin_exams"))
        self.admin_client.post(
            reverse("admin_exam_add"),
            {"course": other.pk, "exam_date": "2030-01-11", "exam_time": "09:30", "location": "Hall B"},
        )
        page = self.student_client.get(reverse("student_exam_schedule"))
        self.assertContains(page, "Hall A")
        self.assertContains(page, "9:30 AM")
        self.assertNotContains(page, "Hall B")

        clash = self.admin_client.post(
            reverse("admin_exam_add"),
            {"course": other.pk, "exam_date": "2030-01-10", "exam_time": "09:30", "location": "hall a"},
        )
        self.assertContains(clash, "already hosts")
        self.assertEqual(Exam.objects.count(), 2)

        exam = Exam.objects.get(course=course)
        self.admin_client.post(
            reverse("admin_exam_edit", args=[exam.pk]),
            {"course": course.pk, "exam_date": "2030-02-01", "exam_time": "14:00", "location": "Hall C"},
        )
        page = self.student_client.get(reverse("student_exam_schedule"))
        self.assertContains(page, "Hall C")
        self.assertNotContains(page, "Hall A")
        self.admin_client.post(reverse("admin_exam_delete", args=[exam.pk]))
        self.assertNotContains(self.student_client.get(reverse("student_exam_schedule")), "Hall C")

    def test_dashboard_shows_todays_classes_and_upcoming_exams(self):
        course = self._course("CS101")
        Enrollment.objects.create(student=self.student, course=course)
        today = timezone.localdate()
        self._meeting(course, weekday=today.weekday(), room="Lab 42")
        Exam.objects.create(course=course, exam_date=today + timedelta(days=3),
                            exam_time=time(9), location="Hall Z")
        page = self.student_client.get(reverse("student_home"))
        self.assertContains(page, "Lab 42")
        self.assertContains(page, "Hall Z")

    def test_every_new_admin_and_student_page_renders(self):
        course = self._course("CS101")
        meeting = self._meeting(course)
        exam = Exam.objects.create(course=course, exam_date=date(2030, 1, 1),
                                   exam_time=time(9), location="H")
        for name, args in (
            ("admin_offerings", []), ("admin_timetable", []), ("admin_timetable_add", []),
            ("admin_timetable_edit", [meeting.pk]), ("admin_timetable_delete", [meeting.pk]),
            ("admin_exams", []), ("admin_exam_add", []), ("admin_exam_edit", [exam.pk]),
            ("admin_exam_delete", [exam.pk]), ("admin_courses", []), ("admin_students", []),
            ("administrator_home", []),
        ):
            with self.subTest(page=name):
                self.assertEqual(self.admin_client.get(reverse(name, args=args)).status_code, 200)
        for name in ("student_courses", "student_profile", "student_home"):
            with self.subTest(page=name):
                self.assertEqual(self.student_client.get(reverse(name)).status_code, 200)

    def test_migration_backfill_logic_keeps_existing_registrations_offered(self):
        # Mirrors migration 0005: an enrolled course is offered to the student's year.
        course = self._course("CS101", years=())
        Enrollment.objects.create(student=self.student, course=course)
        from importlib import import_module
        from django.apps import apps
        import_module("main.migrations.0005_backfill_academic_years").backfill(apps, None)
        self.assertTrue(CourseOffering.objects.filter(course=course, academic_year=1).exists())


class GPACalculationTests(PortalTestBase):
    def _grade(self, student, course, grade):
        enrollment, _ = Enrollment.objects.get_or_create(student=student, course=course)
        enrollment.apply_grade(None if grade is None else Decimal(str(grade)))
        return enrollment

    def test_course_points_and_credit_weighted_overall_gpa(self):
        cs, ma, ph = self._course("CS101", 3), self._course("MA101", 2), self._course("PH101", 1)
        self._grade(self.student, cs, 95)   # 4.0
        self._grade(self.student, ma, 88)   # 3.3
        self._grade(self.student, ph, 50)   # 0.0 (F)
        enrollments = graded = list(
            Enrollment.objects.filter(student=self.student).select_related("course").order_by("course__course_code")
        )
        gpa = calculate_gpa(enrollments)
        points = {e.course.course_code: e.gpa_points for e in enrollments}
        self.assertEqual(points, {"CS101": Decimal("4.0"), "MA101": Decimal("3.3"), "PH101": Decimal("0.0")})
        # (4.0*3 + 3.3*2 + 0.0*1) / 6 = 3.10
        self.assertEqual(gpa, Decimal("3.10"))
        self.assertEqual(student_gpa(self.student), Decimal("3.10"))

    def test_boundary_grades_map_to_expected_points(self):
        from .services import gpa_points
        table = {93: "4.0", "92.99": "3.7", 90: "3.7", 87: "3.3", 83: "3.0", 80: "2.7",
                 77: "2.3", 73: "2.0", 72: "1.0", 60: "1.0", "59.99": "0.0", 0: "0.0", 100: "4.0"}
        for score, expected in table.items():
            with self.subTest(score=score):
                self.assertEqual(gpa_points(Decimal(str(score))), Decimal(expected))

    def test_gpa_updates_dynamically_when_grades_are_added_changed_or_removed(self):
        cs, ma = self._course("CS101", 3), self._course("MA101", 3)
        self.assertIsNone(student_gpa(self.student))
        self.assertContains(self.student_client.get(reverse("student_profile")), "No graded courses yet")

        for course, grade, expected in ((cs, 95, "4.00"), (ma, 75, "3.00")):
            enrollment = Enrollment.objects.create(student=self.student, course=course)
            response = self.admin_client.post(
                f"{reverse('admin_grades')}?student={self.student.user_id}&enrollment={enrollment.pk}",
                {"grade": grade}, follow=True,
            )
            self.assertContains(response, f"Cumulative GPA is now {expected}")
        # (4.0 + 2.0) / 2
        self.assertContains(self.student_client.get(reverse("student_profile")), "3.00 / 4.00")

        ma_enrollment = Enrollment.objects.get(course=ma)
        self.admin_client.post(
            f"{reverse('admin_grades')}?student={self.student.user_id}&enrollment={ma_enrollment.pk}",
            {"grade": 91},
        )
        self.assertContains(self.student_client.get(reverse("student_profile")), "3.85 / 4.00")
        self.assertContains(self.student_client.get(reverse("student_grades")), "3.85 / 4.00")

    def test_dropped_courses_and_ungraded_courses_do_not_affect_gpa(self):
        cs, ma, ph = self._course("CS101", 3), self._course("MA101", 3), self._course("PH101", 3)
        self._grade(self.student, cs, 80)  # 2.7
        Enrollment.objects.create(student=self.student, course=ma)  # registered, no grade
        dropped = self._grade(self.student, ph, 95)
        dropped.status = Enrollment.Status.DROPPED
        dropped.save(update_fields=["status"])
        self.assertEqual(student_gpa(self.student), Decimal("2.70"))

    def test_gpa_is_never_stored_and_each_student_has_their_own(self):
        other = self._student("100700", "Other Student")
        cs = self._course("CS101", 3)
        self._grade(self.student, cs, 95)
        self._grade(other, cs, 60)
        self.assertEqual(student_gpa(self.student), Decimal("4.00"))
        self.assertEqual(student_gpa(other), Decimal("1.00"))
        self.assertFalse(any(f.name == "gpa" for f in User._meta.get_fields()))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OTPEmailDeliveryTests(PortalTestBase):
    def setUp(self):
        super().setUp()
        mail.outbox.clear()

    def test_otp_goes_only_to_the_users_registered_email_and_never_to_the_page(self):
        response = self.client.post(
            reverse("password_change_request"), {"university_id": self.student.user_id}, follow=True
        )
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["100231@edu.eg.com"])
        code = re.search(r"\b\d{6}\b", message.body).group()
        self.assertNotIn(code, response.content.decode())
        self.assertContains(response, "A one-time password has been sent to")
        self.assertContains(response, "10****@edu.eg.com")
        self.assertNotContains(response, "100231@edu.eg.com")

    def test_each_user_gets_their_own_code_at_their_own_address(self):
        other = self._student("100232", "Mariam Ibrahim")
        for student in (self.student, other):
            self.client_class().post(
                reverse("password_change_request"), {"university_id": student.user_id}
            )
        self.assertEqual([m.to for m in mail.outbox], [["100231@edu.eg.com"], ["100232@edu.eg.com"]])
        codes = [re.search(r"\b\d{6}\b", m.body).group() for m in mail.outbox]
        otp = self.student.password_otps.get()
        self.assertTrue(otp.verify_code(codes[0]) or codes[0] == codes[1])
        self.assertTrue(other.password_otps.get().verify_code(codes[1]))

    def test_authenticated_student_and_admin_otps_are_emailed_with_confirmation(self):
        for client, user in ((self.student_client, self.student), (self.admin_client, self.admin)):
            mail.outbox.clear()
            response = client.post(reverse("authenticated_password_change"), follow=True)
            self.assertEqual(mail.outbox[0].to, [user.email])
            self.assertContains(response, "has been sent to")
            self.assertEqual(response.redirect_chain[-1][0], reverse("verify_password_otp"))

    def test_email_failure_is_reported_and_leaves_no_usable_code(self):
        previous = PasswordOTP(user=self.student, expires_at=timezone.now() + timedelta(minutes=5))
        previous.set_code("111111")
        previous.save()
        for error in (SMTPException("down"), ConnectionRefusedError("refused"), TimeoutError("slow")):
            with self.subTest(error=type(error).__name__):
                with mock.patch("main.views.send_mail", side_effect=error):
                    response = self.client.post(
                        reverse("password_change_request"), {"university_id": self.student.user_id}
                    )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "send the verification code")
                self.assertNotIn("pending_password_reset_user_id", self.client.session)
                self.assertEqual(self.student.password_otps.count(), 1)
        previous.refresh_from_db()
        self.assertFalse(previous.used)

    def test_email_not_accepted_by_backend_counts_as_failure(self):
        with mock.patch("main.views.send_mail", return_value=0):
            response = self.client.post(
                reverse("password_change_request"), {"university_id": self.student.user_id}
            )
        self.assertContains(response, "send the verification code")
        self.assertFalse(self.student.password_otps.exists())

    def test_authenticated_change_failure_shows_error_without_a_code_page(self):
        with mock.patch("main.views.send_mail", side_effect=SMTPException("down")):
            response = self.student_client.post(reverse("authenticated_password_change"))
        self.assertContains(response, "send the verification code")
        self.assertFalse(self.student.password_otps.exists())

    def test_new_code_replaces_older_ones_after_a_successful_send(self):
        self.client.post(reverse("password_change_request"), {"university_id": self.student.user_id})
        self.client.post(reverse("password_change_request"), {"university_id": self.student.user_id})
        first_code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()
        latest_code = re.search(r"\b\d{6}\b", mail.outbox[1].body).group()
        otps = list(self.student.password_otps.order_by("created_at", "pk"))
        self.assertTrue(otps[0].used)
        self.assertFalse(otps[1].used)
        if first_code != latest_code:
            response = self.client.post(reverse("verify_password_otp"), {"otp": first_code})
            self.assertContains(response, "invalid or expired")
        response = self.client.post(reverse("verify_password_otp"), {"otp": latest_code})
        self.assertRedirects(response, reverse("reset_student_password"))

    def test_verify_page_never_contains_a_code(self):
        self.client.post(reverse("password_change_request"), {"university_id": self.student.user_id})
        code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()
        page = self.client.get(reverse("verify_password_otp"))
        self.assertNotContains(page, code)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
                       EMAIL_HOST="127.0.0.1", EMAIL_PORT=1, EMAIL_TIMEOUT=2)
    def test_unreachable_smtp_server_gives_a_friendly_error(self):
        response = self.client.post(
            reverse("password_change_request"), {"university_id": self.student.user_id}
        )
        self.assertContains(response, "send the verification code")
        self.assertFalse(self.student.password_otps.exists())
