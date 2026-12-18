import re
import secrets

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    ACADEMIC_YEAR_CHOICES,
    Announcement,
    Attendance,
    ClassSchedule,
    Course,
    CourseOffering,
    Enrollment,
    Exam,
    User,
)

TEXT = {"class": "form__input"}
SELECT = {"class": "form__input form__select"}
STUDENT_ID_PATTERN = re.compile(r"^[0-9]{4,20}$")


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "content"]
        widgets = {
            "title": forms.TextInput(attrs=TEXT),
            "content": forms.Textarea(attrs={"class": "form__input form__textarea", "rows": 6}),
        }

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if not title:
            raise ValidationError("A title is required.")
        return title

    def clean_content(self):
        content = self.cleaned_data["content"].strip()
        if not content:
            raise ValidationError("The announcement content is required.")
        return content


class CourseForm(forms.ModelForm):
    """Course catalog entry plus its (optional) weekly meeting and exam.

    The meeting and exam are what students see on their Schedule and Exam
    Schedule pages, so they are managed together with the course.
    """

    weekday = forms.TypedChoiceField(
        required=False,
        choices=[("", "No weekly meeting")] + list(ClassSchedule.Weekday.choices),
        coerce=int,
        empty_value=None,
        widget=forms.Select(attrs=SELECT),
    )
    start_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
    )
    end_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
    )
    location = forms.CharField(
        required=False, max_length=150, widget=forms.TextInput(attrs=TEXT)
    )
    instructor = forms.CharField(
        required=False, max_length=150, widget=forms.TextInput(attrs=TEXT)
    )
    exam_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={**TEXT, "type": "date"}, format="%Y-%m-%d")
    )
    exam_time = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
    )
    exam_location = forms.CharField(
        required=False, max_length=150, widget=forms.TextInput(attrs=TEXT)
    )

    class Meta:
        model = Course
        fields = [
            "course_code",
            "course_name",
            "credit_hours",
            "capacity",
            "prerequisite_course",
        ]
        widgets = {
            "course_code": forms.TextInput(attrs={**TEXT, "placeholder": "e.g. CS305"}),
            "course_name": forms.TextInput(attrs=TEXT),
            "credit_hours": forms.NumberInput(attrs={**TEXT, "min": 1, "max": 6}),
            "capacity": forms.NumberInput(attrs={**TEXT, "min": 1}),
            "prerequisite_course": forms.Select(attrs=SELECT),
        }
        labels = {"prerequisite_course": "Prerequisite course"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prerequisite_course"].required = False
        self.fields["prerequisite_course"].empty_label = "No prerequisite"
        queryset = Course.objects.all()
        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        self.fields["prerequisite_course"].queryset = queryset
        self._meeting = None
        self._exam = None
        if self.instance.pk and not self.is_bound:
            self._meeting = self.instance.class_schedules.order_by("weekday", "start_time").first()
            self._exam = self.instance.exams.order_by("exam_date", "exam_time").first()
            if self._meeting:
                self.initial.update(
                    weekday=self._meeting.weekday,
                    start_time=self._meeting.start_time,
                    end_time=self._meeting.end_time,
                    location=self._meeting.location,
                    instructor=self._meeting.instructor,
                )
            if self._exam:
                self.initial.update(
                    exam_date=self._exam.exam_date,
                    exam_time=self._exam.exam_time,
                    exam_location=self._exam.location,
                )

    def clean_course_code(self):
        code = self.cleaned_data["course_code"].strip().upper()
        if not code:
            raise ValidationError("A course code is required.")
        clash = Course.objects.filter(course_code__iexact=code)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("A course with this code already exists.")
        return code

    def clean_course_name(self):
        name = self.cleaned_data["course_name"].strip()
        if not name:
            raise ValidationError("A course name is required.")
        return name

    def clean_credit_hours(self):
        hours = self.cleaned_data["credit_hours"]
        if not 1 <= hours <= 6:
            raise ValidationError("Credit hours must be between 1 and 6.")
        return hours

    def clean_capacity(self):
        capacity = self.cleaned_data["capacity"]
        if capacity < 1:
            raise ValidationError("Capacity must be at least 1.")
        if self.instance.pk:
            in_use = self.instance.active_enrollment_count()
            if capacity < in_use:
                raise ValidationError(
                    f"Capacity cannot be lower than the {in_use} students already enrolled."
                )
        return capacity

    def clean(self):
        cleaned = super().clean()
        prerequisite = cleaned.get("prerequisite_course")
        if prerequisite and self.instance.pk:
            seen = set()
            node = prerequisite
            while node is not None and node.pk not in seen:
                if node.pk == self.instance.pk:
                    self.add_error(
                        "prerequisite_course",
                        "A course cannot depend on itself, directly or indirectly.",
                    )
                    break
                seen.add(node.pk)
                node = node.prerequisite_course

        meeting_fields = ("weekday", "start_time", "end_time", "location")
        provided = [cleaned.get(name) not in (None, "") for name in meeting_fields]
        if any(provided) and not all(provided):
            raise ValidationError(
                "Complete the weekday, start time, end time and room for the weekly "
                "meeting, or leave all of them empty."
            )
        if all(provided) and cleaned["start_time"] >= cleaned["end_time"]:
            self.add_error("end_time", "The class must end after it starts.")

        exam_fields = ("exam_date", "exam_time", "exam_location")
        provided = [cleaned.get(name) not in (None, "") for name in exam_fields]
        if any(provided) and not all(provided):
            raise ValidationError(
                "Complete the exam date, time and location, or leave all of them empty."
            )
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        course = super().save(commit=True)
        data = self.cleaned_data
        if data.get("weekday") is not None and data.get("start_time"):
            meeting = course.class_schedules.order_by("weekday", "start_time").first()
            if meeting is None:
                meeting = ClassSchedule(course=course)
            meeting.weekday = data["weekday"]
            meeting.start_time = data["start_time"]
            meeting.end_time = data["end_time"]
            meeting.location = data["location"].strip()
            meeting.instructor = data.get("instructor", "").strip()
            meeting.save()
        if data.get("exam_date"):
            exam = course.exams.order_by("exam_date", "exam_time").first()
            if exam is None:
                exam = Exam(course=course)
            exam.exam_date = data["exam_date"]
            exam.exam_time = data["exam_time"]
            exam.location = data["exam_location"].strip()
            exam.save()
        return course


MAX_PICTURE_BYTES = 2 * 1024 * 1024
ALLOWED_PICTURE_FORMATS = {"JPEG", "PNG", "WEBP"}


class ProfilePictureForm(forms.Form):
    """The only profile field a student may change."""

    profile_picture = forms.ImageField(
        error_messages={
            "required": "Choose a picture to upload.",
            "invalid_image": "Upload a valid JPEG, PNG or WebP image.",
        },
    )

    def clean_profile_picture(self):
        picture = self.cleaned_data["profile_picture"]
        if picture.size > MAX_PICTURE_BYTES:
            raise ValidationError("The picture must be 2 MB or smaller.")
        image_format = getattr(getattr(picture, "image", None), "format", None)
        if image_format not in ALLOWED_PICTURE_FORMATS:
            raise ValidationError("Upload a valid JPEG, PNG or WebP image.")
        return picture


class StudentEditForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "phone", "academic_year", "address"]
        widgets = {
            "academic_year": forms.Select(attrs=SELECT),
            "full_name": forms.TextInput(attrs=TEXT),
            "phone": forms.TextInput(attrs={**TEXT, "type": "tel"}),
            "address": forms.Textarea(attrs={"class": "form__input form__textarea", "rows": 3}),
        }

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if not name:
            raise ValidationError("A full name is required.")
        return name

    def clean_phone(self):
        return self.cleaned_data["phone"].strip()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["academic_year"].required = True
        self.fields["academic_year"].choices = [("", "Select year")] + ACADEMIC_YEAR_CHOICES


class StudentCreateForm(forms.Form):
    user_id = forms.CharField(
        label="Student ID",
        max_length=20,
        widget=forms.TextInput(attrs={**TEXT, "inputmode": "numeric"}),
    )
    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs=TEXT))
    phone = forms.CharField(
        required=False, max_length=30, widget=forms.TextInput(attrs={**TEXT, "type": "tel"})
    )
    academic_year = forms.TypedChoiceField(
        choices=[("", "Select year")] + ACADEMIC_YEAR_CHOICES,
        coerce=int,
        widget=forms.Select(attrs=SELECT),
    )
    address = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form__input form__textarea", "rows": 3}),
    )

    def clean_user_id(self):
        user_id = self.cleaned_data["user_id"].strip()
        if not STUDENT_ID_PATTERN.match(user_id):
            raise ValidationError("A student ID must contain 4 to 20 digits.")
        if User.objects.filter(user_id=user_id).exists():
            raise ValidationError("An account with this ID already exists.")
        if User.objects.filter(email=User.student_email_for(user_id)).exists():
            raise ValidationError("An account with this email already exists.")
        return user_id

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if not name:
            raise ValidationError("A full name is required.")
        return name

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if phone:
            probe = User(phone=phone)
            try:
                probe.clean()
            except ValidationError as error:
                raise ValidationError(error.message_dict["phone"])
        return phone

    def save(self):
        """Create the student with a random temporary password (first login required)."""
        password = secrets.token_urlsafe(9) + "#7a"
        user = User.objects.create_user(
            user_id=self.cleaned_data["user_id"],
            full_name=self.cleaned_data["full_name"],
            password=password,
            role=User.Role.STUDENT,
            phone=self.cleaned_data["phone"],
            academic_year=self.cleaned_data["academic_year"],
            address=self.cleaned_data["address"].strip(),
        )
        return user, password


class StudentEnrollmentForm(forms.Form):
    """Registers a student in, or drops them from, the courses of the catalog."""

    courses = forms.ModelMultipleChoiceField(
        queryset=Course.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Registered courses",
    )

    def __init__(self, student, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.student = student
        existing = {
            enrollment.course_id: enrollment
            for enrollment in Enrollment.objects.filter(student=student)
        }
        self.locked = [
            enrollment
            for enrollment in existing.values()
            if enrollment.status in (Enrollment.Status.PASSED, Enrollment.Status.FAILED)
        ]
        locked_ids = [enrollment.course_id for enrollment in self.locked]
        self.fields["courses"].queryset = Course.objects.exclude(pk__in=locked_ids)
        offered_ids = set(
            CourseOffering.objects.filter(academic_year=student.academic_year)
            .values_list("course_id", flat=True)
        )

        def label(course):
            text = f"{course.course_code} - {course.course_name} ({course.credit_hours} cr)"
            if course.pk not in offered_ids:
                text += " - not offered to this student's year"
            return text

        self.fields["courses"].label_from_instance = label
        self.existing = existing
        if not self.is_bound:
            self.initial["courses"] = [
                course_id
                for course_id, enrollment in existing.items()
                if enrollment.status == Enrollment.Status.REGISTERED
            ]

    def clean_courses(self):
        selected = self.cleaned_data["courses"]
        for course in selected:
            current = self.existing.get(course.pk)
            if current and current.status == Enrollment.Status.REGISTERED:
                continue
            prerequisite = course.prerequisite_course
            if prerequisite and not Enrollment.objects.filter(
                student=self.student,
                course=prerequisite,
                status=Enrollment.Status.PASSED,
            ).exists():
                raise ValidationError(
                    f"{course.course_code} requires {prerequisite.course_code} to be passed first."
                )
            if course.active_enrollment_count() >= course.capacity:
                raise ValidationError(f"{course.course_code} is full.")
        return selected

    @transaction.atomic
    def save(self):
        selected_ids = {course.pk for course in self.cleaned_data["courses"]}
        for course in self.cleaned_data["courses"]:
            current = self.existing.get(course.pk)
            if current is None:
                Enrollment.objects.create(student=self.student, course=course)
            elif current.status == Enrollment.Status.DROPPED:
                current.status = Enrollment.Status.REGISTERED
                current.grade = None
                current.save(update_fields=["status", "grade"])
        for course_id, current in self.existing.items():
            if (
                current.status == Enrollment.Status.REGISTERED
                and course_id not in selected_ids
            ):
                current.status = Enrollment.Status.DROPPED
                current.grade = None
                current.save(update_fields=["status", "grade"])


class GradeForm(forms.Form):
    grade = forms.DecimalField(
        label="Grade (%)",
        min_value=0,
        max_value=100,
        max_digits=5,
        decimal_places=2,
        widget=forms.NumberInput(attrs={**TEXT, "step": "0.01", "min": 0, "max": 100}),
    )


class AttendanceForm(forms.Form):
    date = forms.DateField(
        widget=forms.DateInput(attrs={**TEXT, "type": "date"}, format="%Y-%m-%d")
    )
    status = forms.ChoiceField(
        choices=Attendance.Status.choices, widget=forms.RadioSelect
    )

    def clean_date(self):
        value = self.cleaned_data["date"]
        if value > timezone.localdate():
            raise ValidationError("Attendance cannot be recorded for a future date.")
        return value


class OfferingsForm(forms.Form):
    """Which courses are open for registration in one academic year."""

    courses = forms.ModelMultipleChoiceField(
        queryset=Course.objects.all(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Courses available to this year",
    )

    def __init__(self, academic_year, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.academic_year = academic_year
        self.fields["courses"].label_from_instance = (
            lambda course: f"{course.course_code} - {course.course_name} ({course.credit_hours} cr)"
        )
        if not self.is_bound:
            self.initial["courses"] = list(
                CourseOffering.objects.filter(academic_year=academic_year)
                .values_list("course_id", flat=True)
            )

    @transaction.atomic
    def save(self):
        selected = {course.pk for course in self.cleaned_data["courses"]}
        existing = set(
            CourseOffering.objects.filter(academic_year=self.academic_year)
            .values_list("course_id", flat=True)
        )
        CourseOffering.objects.filter(
            academic_year=self.academic_year, course_id__in=existing - selected
        ).delete()
        CourseOffering.objects.bulk_create(
            [
                CourseOffering(course_id=course_id, academic_year=self.academic_year)
                for course_id in selected - existing
            ]
        )
        return len(selected)


class ClassScheduleForm(forms.ModelForm):
    class Meta:
        model = ClassSchedule
        fields = ["course", "weekday", "start_time", "end_time", "location", "instructor"]
        widgets = {
            "course": forms.Select(attrs=SELECT),
            "weekday": forms.Select(attrs=SELECT),
            "start_time": forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
            "end_time": forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
            "location": forms.TextInput(attrs=TEXT),
            "instructor": forms.TextInput(attrs=TEXT),
        }
        labels = {"location": "Lecture room"}

    def clean_location(self):
        location = self.cleaned_data["location"].strip()
        if not location:
            raise ValidationError("A lecture room is required.")
        return location

    def clean(self):
        cleaned = super().clean()
        weekday = cleaned.get("weekday")
        start, end = cleaned.get("start_time"), cleaned.get("end_time")
        if start and end:
            if start >= end:
                self.add_error("end_time", "The class must end after it starts.")
            elif weekday is not None:
                overlapping = ClassSchedule.objects.filter(
                    weekday=weekday, start_time__lt=end, end_time__gt=start
                ).exclude(pk=self.instance.pk).select_related("course")
                room = cleaned.get("location")
                instructor = (cleaned.get("instructor") or "").strip()
                for other in overlapping:
                    if room and other.location.lower() == room.lower():
                        raise ValidationError(
                            f"Room {other.location} is already used by {other.course.course_code} at that time."
                        )
                    if instructor and other.instructor.lower() == instructor.lower():
                        raise ValidationError(
                            f"{other.instructor} already teaches {other.course.course_code} at that time."
                        )
        return cleaned

    def clean_instructor(self):
        return self.cleaned_data["instructor"].strip()


class ExamForm(forms.ModelForm):
    class Meta:
        model = Exam
        fields = ["course", "exam_date", "exam_time", "location"]
        widgets = {
            "course": forms.Select(attrs=SELECT),
            "exam_date": forms.DateInput(attrs={**TEXT, "type": "date"}, format="%Y-%m-%d"),
            "exam_time": forms.TimeInput(attrs={**TEXT, "type": "time"}, format="%H:%M"),
            "location": forms.TextInput(attrs=TEXT),
        }

    def clean_location(self):
        location = self.cleaned_data["location"].strip()
        if not location:
            raise ValidationError("An exam location is required.")
        return location

    def clean(self):
        cleaned = super().clean()
        course, date = cleaned.get("course"), cleaned.get("exam_date")
        time, location = cleaned.get("exam_time"), cleaned.get("location")
        if course and date and time and location:
            clash = Exam.objects.filter(
                exam_date=date, exam_time=time, location__iexact=location
            ).exclude(pk=self.instance.pk).select_related("course").first()
            if clash:
                raise ValidationError(
                    f"{clash.location} already hosts the {clash.course.course_code} exam at that time."
                )
        return cleaned
