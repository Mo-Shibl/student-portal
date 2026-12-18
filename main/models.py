import re
import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


PHONE_PATTERN = re.compile(r"^\+?[0-9 ()\-.]+$")
PHONE_ERROR = (
    "Enter a valid phone number (7-15 digits; spaces, dashes, dots, "
    "parentheses and a leading + are allowed)."
)


def is_valid_phone(value):
    value = value.strip()
    digits = sum(character.isdigit() for character in value)
    return bool(PHONE_PATTERN.match(value)) and 7 <= digits <= 15


MAX_ACADEMIC_YEAR = 6
ACADEMIC_YEAR_CHOICES = [(year, f"Year {year}") for year in range(1, MAX_ACADEMIC_YEAR + 1)]


def profile_picture_path(instance, filename):
    """Unguessable per-student file name; the client's file name is never reused."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    if extension not in ("jpg", "jpeg", "png", "webp"):
        extension = "jpg"
    return f"profile_pictures/{instance.user_id}/{uuid.uuid4().hex}.{extension}"


class UserManager(models.Manager):
    def create_user(
        self,
        user_id,
        full_name,
        password,
        role="Student",
        email=None,
        **extra_fields,
    ):
        user_id = str(user_id).strip()
        full_name = full_name.strip()
        if not user_id:
            raise ValueError("A user ID is required.")
        if not full_name:
            raise ValueError("A full name is required.")
        if not password:
            raise ValueError("A password is required.")

        if role == User.Role.STUDENT:
            email = User.student_email_for(user_id)
        elif not email:
            raise ValueError("An email address is required for administrators.")

        first_login = extra_fields.pop("first_login", role == User.Role.STUDENT)
        user = self.model(
            user_id=user_id,
            full_name=full_name,
            email=email,
            role=role,
            first_login=first_login,
            **extra_fields,
        )
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user


class User(models.Model):
    class Role(models.TextChoices):
        STUDENT = "Student", "Student"
        ADMINISTRATOR = "Administrator", "Administrator"

    user_id = models.CharField(max_length=32, primary_key=True)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    password_hash = models.CharField(max_length=256)
    role = models.CharField(max_length=20, choices=Role.choices)
    first_login = models.BooleanField(default=False)
    phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    academic_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        choices=ACADEMIC_YEAR_CHOICES,
        help_text="Students only. Decides which courses the student can register for.",
    )
    profile_picture = models.ImageField(
        upload_to=profile_picture_path,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    class Meta:
        db_table = "users"
        constraints = [
            models.CheckConstraint(
                condition=Q(role="Student")
                | Q(role="Administrator", first_login=False),
                name="users_admin_no_first_login",
            ),
        ]

    @staticmethod
    def student_email_for(user_id):
        return f"{str(user_id).strip().lower()}@{settings.STUDENT_EMAIL_DOMAIN}"

    def set_password(self, raw_password):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password_hash)

    def clean(self):
        super().clean()
        if self.phone and not is_valid_phone(self.phone):
            raise ValidationError({"phone": PHONE_ERROR})
        if self.role == self.Role.STUDENT:
            expected_email = self.student_email_for(self.user_id)
            if self.email and self.email.lower() != expected_email:
                raise ValidationError(
                    {"email": "Student email must be generated from the student ID."}
                )
        elif self.role == self.Role.ADMINISTRATOR and self.first_login:
            raise ValidationError(
                {"first_login": "Administrator accounts cannot use first-login password change."}
            )
        if self.role == self.Role.ADMINISTRATOR and self.academic_year is not None:
            raise ValidationError(
                {"academic_year": "Only students have an academic year."}
            )

    def __str__(self):
        return f"{self.full_name} ({self.user_id})"


class PasswordOTP(models.Model):
    otp_id = models.AutoField(primary_key=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="password_otps",
    )
    otp_code_hash = models.CharField(max_length=256)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "password_otp"
        indexes = [
            models.Index(fields=["user", "used", "expires_at"]),
        ]

    def set_code(self, code):
        self.otp_code_hash = make_password(str(code))

    def verify_code(self, code):
        return (
            not self.used
            and self.expires_at > timezone.now()
            and check_password(str(code), self.otp_code_hash)
        )

    def __str__(self):
        return f"Password OTP for {self.user_id}"


class Course(models.Model):
    course_id = models.AutoField(primary_key=True)
    course_code = models.CharField(max_length=20, unique=True)
    course_name = models.CharField(max_length=150)
    credit_hours = models.PositiveSmallIntegerField()
    capacity = models.PositiveIntegerField()
    prerequisite_course = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dependent_courses",
    )

    class Meta:
        db_table = "courses"
        ordering = ["course_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(credit_hours__gt=0),
                name="courses_credit_hours_positive",
            ),
        ]

    def offered_years(self):
        return sorted(offering.academic_year for offering in self.offerings.all())

    def active_enrollment_count(self):
        """Seats in use: every enrollment that has not been dropped."""
        return self.enrollments.exclude(status=Enrollment.Status.DROPPED).count()

    def __str__(self):
        return f"{self.course_code} - {self.course_name}"


class CourseOffering(models.Model):
    """A course that is open for registration to one academic year."""

    offering_id = models.AutoField(primary_key=True)
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="offerings",
    )
    academic_year = models.PositiveSmallIntegerField(choices=ACADEMIC_YEAR_CHOICES)

    class Meta:
        db_table = "course_offerings"
        ordering = ["academic_year", "course__course_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["course", "academic_year"],
                name="course_offering_unique",
            ),
            models.CheckConstraint(
                condition=Q(academic_year__gte=1, academic_year__lte=MAX_ACADEMIC_YEAR),
                name="course_offering_year_valid",
            ),
        ]

    def __str__(self):
        return f"{self.course.course_code} offered to year {self.academic_year}"


class ClassSchedule(models.Model):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    schedule_id = models.AutoField(primary_key=True)
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="class_schedules",
    )
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    location = models.CharField(max_length=150)
    instructor = models.CharField(max_length=150, blank=True)

    class Meta:
        db_table = "class_schedules"
        ordering = ["weekday", "start_time", "course__course_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(weekday__gte=0, weekday__lte=6),
                name="class_schedule_weekday_valid",
            ),
            models.CheckConstraint(
                condition=Q(start_time__lt=F("end_time")),
                name="class_schedule_end_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.course.course_code} class on {self.get_weekday_display()}"


class Enrollment(models.Model):
    class Status(models.TextChoices):
        REGISTERED = "Registered", "Registered"
        DROPPED = "Dropped", "Dropped"
        PASSED = "Passed", "Passed"
        FAILED = "Failed", "Failed"

    PASS_MARK = Decimal("60")

    enrollment_id = models.AutoField(primary_key=True)
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    grade = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.REGISTERED,
    )

    class Meta:
        db_table = "enrollments"
        constraints = [
            models.UniqueConstraint(
                fields=["student", "course"],
                name="enrollment_student_course_unique",
            ),
        ]

    def clean(self):
        super().clean()
        if self.student_id and self.student.role != User.Role.STUDENT:
            raise ValidationError({"student": "Enrollments must belong to a student."})
        if self.grade is not None and not (Decimal("0") <= self.grade <= Decimal("100")):
            raise ValidationError({"grade": "A grade must be between 0 and 100."})

    @classmethod
    def result_for(cls, grade):
        """Pass/Fail outcome for a numeric grade (None when there is no grade)."""
        if grade is None:
            return None
        return cls.Status.PASSED if Decimal(grade) >= cls.PASS_MARK else cls.Status.FAILED

    def apply_grade(self, grade):
        """Store a grade and keep the Passed/Failed status in step with it."""
        self.grade = grade
        self.status = self.result_for(grade) or self.Status.REGISTERED
        self.save(update_fields=["grade", "status"])

    def __str__(self):
        return f"{self.student_id} - {self.course.course_code}"


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "Present", "Present"
        ABSENT = "Absent", "Absent"
        LATE = "Late", "Late"

    attendance_id = models.AutoField(primary_key=True)
    enrollment = models.ForeignKey(
        Enrollment,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)

    class Meta:
        db_table = "attendance"
        constraints = [
            models.UniqueConstraint(
                fields=["enrollment", "date"],
                name="attendance_enrollment_date_unique",
            ),
        ]

    def __str__(self):
        return f"{self.enrollment} on {self.date}: {self.status}"


class Announcement(models.Model):
    announcement_id = models.AutoField(primary_key=True)
    admin = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="announcements",
    )
    title = models.CharField(max_length=200)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "announcements"
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        if self.admin_id and self.admin.role != User.Role.ADMINISTRATOR:
            raise ValidationError({"admin": "Announcements must be created by an administrator."})

    def __str__(self):
        return self.title


class StudentRequest(models.Model):
    class Type(models.TextChoices):
        REQUEST = "Request", "Request"
        COMPLAINT = "Complaint", "Complaint"

    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        APPROVED = "Approved", "Approved"
        REJECTED = "Rejected", "Rejected"

    request_id = models.AutoField(primary_key=True)
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="requests",
    )
    request_type = models.CharField(
        max_length=10,
        choices=Type.choices,
        default=Type.REQUEST,
    )
    subject = models.CharField(max_length=200, blank=True)
    details = models.TextField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_requests",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "requests"
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        if self.student_id and self.student.role != User.Role.STUDENT:
            raise ValidationError({"student": "Requests must belong to a student."})
        if not self.subject.strip():
            raise ValidationError({"subject": "A subject is required."})
        if self.reviewed_by_id and self.reviewed_by.role != User.Role.ADMINISTRATOR:
            raise ValidationError({"reviewed_by": "Requests must be reviewed by an administrator."})

    def __str__(self):
        return f"Request {self.request_id} ({self.status})"


class Exam(models.Model):
    exam_id = models.AutoField(primary_key=True)
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name="exams",
    )
    exam_date = models.DateField()
    exam_time = models.TimeField()
    location = models.CharField(max_length=150)

    class Meta:
        db_table = "exams"
        ordering = ["exam_date", "exam_time"]

    def __str__(self):
        return f"{self.course.course_code} exam on {self.exam_date}"
