from io import StringIO
import re
from datetime import timedelta

from django.core import mail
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
        self.assertContains(response, "7 services")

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

    def test_unknown_student_id_also_redirects_to_otp_without_sending_email(self):
        response = self.client.post(
            reverse("password_change_request"),
            {"university_id": "999999"},
        )

        self.assertRedirects(response, reverse("verify_password_otp"))
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.get(reverse("verify_password_otp"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Verify your OTP")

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
        self.assertContains(response, "7 services")
        self.assertEqual(self.client.get("/student/courses/").status_code, 404)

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

    def test_profile_edits_are_saved_to_the_user_record(self):
        response = self.client.post(
            reverse("student_profile"),
            {"full_name": "Jordan M. Mitchell", "phone": "+1 (617) 555-0123"},
        )

        self.assertRedirects(response, reverse("student_profile"))
        self.student.refresh_from_db()
        self.assertEqual(self.student.full_name, "Jordan M. Mitchell")
        self.assertEqual(self.student.phone, "+1 (617) 555-0123")

        response = self.client.post(
            reverse("student_profile"),
            {"full_name": "", "phone": self.student.phone},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field cannot be blank")
        self.assertContains(response, "Jordan M. Mitchell")
        self.student.refresh_from_db()
        self.assertEqual(self.student.full_name, "Jordan M. Mitchell")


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
