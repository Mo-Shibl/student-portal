"""Administrator-side services.

Every view here works on the same database tables the student pages read, so
whatever an administrator saves (announcements, courses, grades, attendance,
student details, request decisions) is what students see on their next page
load.
"""

from functools import wraps

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    AnnouncementForm,
    AttendanceForm,
    ClassScheduleForm,
    CourseForm,
    ExamForm,
    GradeForm,
    OfferingsForm,
    StudentCreateForm,
    StudentEditForm,
    StudentEnrollmentForm,
)
from .models import (
    ACADEMIC_YEAR_CHOICES,
    Announcement,
    Attendance,
    ClassSchedule,
    Course,
    CourseOffering,
    Enrollment,
    Exam,
    StudentRequest,
    User,
)
from .services import student_gpa
from .views import _session_user


def administrator_required(view):
    """Only a signed-in administrator may reach the view; everyone else is sent to sign in."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = _session_user(request, User.Role.ADMINISTRATOR)
        if user is None:
            return redirect("administrator_login")
        return view(request, user, *args, **kwargs)

    return wrapper


def _students(query=""):
    students = User.objects.filter(role=User.Role.STUDENT).order_by("user_id")
    query = query.strip()
    if query:
        students = students.filter(
            Q(user_id__icontains=query) | Q(full_name__icontains=query)
        )
    return students


def _get_student(student_id):
    return get_object_or_404(User, user_id=student_id, role=User.Role.STUDENT)


# --------------------------------------------------------------------------
# Student requests
# --------------------------------------------------------------------------

@administrator_required
def admin_requests(request, user):
    status = request.GET.get("status", "")
    requests_qs = StudentRequest.objects.select_related("student", "reviewed_by")
    if status in StudentRequest.Status.values:
        requests_qs = requests_qs.filter(status=status)
    else:
        status = ""
    requests_list = list(requests_qs)

    selected = None
    selected_id = request.GET.get("selected", "")
    if selected_id.isdigit():
        selected = next(
            (item for item in requests_list if item.pk == int(selected_id)), None
        )
    if selected is None and requests_list:
        selected = next(
            (item for item in requests_list if item.status == StudentRequest.Status.PENDING),
            requests_list[0],
        )

    return render(
        request,
        "main/admin_requests.html",
        {
            "user": user,
            "requests_list": requests_list,
            "selected": selected,
            "status_filter": status,
            "statuses": StudentRequest.Status.choices,
        },
    )


@administrator_required
@require_POST
def admin_request_decide(request, user, request_id):
    submission = get_object_or_404(StudentRequest, pk=request_id)
    decision = request.POST.get("decision")
    if decision not in ("approve", "reject"):
        messages.error(request, "Choose Approve or Reject.")
        return redirect("admin_requests")
    submission.status = (
        StudentRequest.Status.APPROVED
        if decision == "approve"
        else StudentRequest.Status.REJECTED
    )
    submission.reviewed_by = user
    submission.reviewed_at = timezone.now()
    submission.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    messages.success(
        request,
        f"Request “{submission.subject or submission.request_id}” was "
        f"{submission.status.lower()}.",
    )
    return redirect(f"{reverse('admin_requests')}?selected={submission.pk}")


# --------------------------------------------------------------------------
# Announcements
# --------------------------------------------------------------------------

@administrator_required
def admin_announcements(request, user):
    if request.method == "POST":
        form = AnnouncementForm(request.POST)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.admin = user
            announcement.save()
            messages.success(request, "The announcement was published to students.")
            return redirect("admin_announcements")
    else:
        form = AnnouncementForm()
    return render(
        request,
        "main/admin_announcements.html",
        {
            "user": user,
            "form": form,
            "announcements": Announcement.objects.select_related("admin"),
            "editing": None,
        },
    )


@administrator_required
def admin_announcement_edit(request, user, announcement_id):
    announcement = get_object_or_404(Announcement, pk=announcement_id)
    if request.method == "POST":
        form = AnnouncementForm(request.POST, instance=announcement)
        if form.is_valid():
            form.save()
            messages.success(request, "The announcement was updated.")
            return redirect("admin_announcements")
    else:
        form = AnnouncementForm(instance=announcement)
    return render(
        request,
        "main/admin_announcements.html",
        {
            "user": user,
            "form": form,
            "announcements": Announcement.objects.select_related("admin"),
            "editing": announcement,
        },
    )


@administrator_required
def admin_announcement_delete(request, user, announcement_id):
    announcement = get_object_or_404(Announcement, pk=announcement_id)
    if request.method == "POST":
        announcement.delete()
        messages.success(request, "The announcement was deleted.")
        return redirect("admin_announcements")
    return render(
        request,
        "main/admin_confirm_delete.html",
        {
            "user": user,
            "page_name": "Delete Announcement",
            "heading": "Delete this announcement?",
            "object_label": announcement.title,
            "warning": "Students will no longer see it.",
            "cancel_url": "admin_announcements",
        },
    )


# --------------------------------------------------------------------------
# Courses
# --------------------------------------------------------------------------

@administrator_required
def admin_courses(request, user):
    courses = Course.objects.select_related("prerequisite_course").prefetch_related(
        "offerings"
    ).annotate(
        seats_used=Count(
            "enrollments",
            filter=~Q(enrollments__status=Enrollment.Status.DROPPED),
        )
    )
    return render(request, "main/admin_courses.html", {"user": user, "courses": courses})


@administrator_required
def admin_course_add(request, user):
    if request.method == "POST":
        form = CourseForm(request.POST)
        if form.is_valid():
            course = form.save()
            messages.success(request, f"Course {course.course_code} was added.")
            return redirect("admin_courses")
    else:
        form = CourseForm()
    return render(
        request,
        "main/admin_course_form.html",
        {"user": user, "form": form, "course": None},
    )


@administrator_required
def admin_course_edit(request, user, course_id):
    course = get_object_or_404(Course, pk=course_id)
    if request.method == "POST":
        form = CourseForm(request.POST, instance=Course.objects.get(pk=course.pk))
        if form.is_valid():
            course = form.save()
            messages.success(request, f"Course {course.course_code} was updated.")
            return redirect("admin_courses")
    else:
        form = CourseForm(instance=course)
    return render(
        request,
        "main/admin_course_form.html",
        {"user": user, "form": form, "course": course},
    )


@administrator_required
def admin_course_delete(request, user, course_id):
    course = get_object_or_404(Course, pk=course_id)
    if request.method == "POST":
        code = course.course_code
        with transaction.atomic():
            # Dependent courses simply lose their prerequisite (SET_NULL); the
            # course's enrollments, grades, attendance, meetings and exams are
            # removed with it so no orphaned records remain.
            course.delete()
        messages.success(request, f"Course {code} was deleted.")
        return redirect("admin_courses")
    enrolled = course.enrollments.count()
    graded = course.enrollments.filter(grade__isnull=False).count()
    warning = "This cannot be undone."
    if enrolled:
        warning = (
            f"{enrolled} student enrollment(s), including {graded} recorded grade(s), "
            "together with their attendance, will be removed too. " + warning
        )
    return render(
        request,
        "main/admin_confirm_delete.html",
        {
            "user": user,
            "page_name": "Delete Course",
            "heading": "Delete this course?",
            "object_label": str(course),
            "warning": warning,
            "cancel_url": "admin_courses",
        },
    )


# --------------------------------------------------------------------------
# Student accounts
# --------------------------------------------------------------------------

@administrator_required
def admin_students(request, user):
    query = request.GET.get("q", "")
    return render(
        request,
        "main/admin_students.html",
        {"user": user, "students": _students(query), "query": query},
    )


@administrator_required
def admin_student_add(request, user):
    if request.method == "POST":
        form = StudentCreateForm(request.POST)
        if form.is_valid():
            student, password = form.save()
            return render(
                request,
                "main/admin_student_created.html",
                {"user": user, "student": student, "password": password},
            )
    else:
        form = StudentCreateForm()
    return render(request, "main/admin_student_form.html", {"user": user, "form": form, "student": None})


@administrator_required
def admin_student_edit(request, user, student_id):
    student = _get_student(student_id)
    action = request.POST.get("action") if request.method == "POST" else None
    info_form = StudentEditForm(
        request.POST if action == "info" else None,
        instance=User.objects.get(pk=student.pk),
    )
    enrollment_form = StudentEnrollmentForm(
        student, request.POST if action == "enrollments" else None
    )
    if action == "info" and info_form.is_valid():
        info_form.save()
        messages.success(request, "The student's information was updated.")
        return redirect("admin_student_edit", student_id=student.user_id)
    if action == "enrollments" and enrollment_form.is_valid():
        enrollment_form.save()
        messages.success(request, "The student's course registration was updated.")
        return redirect("admin_student_edit", student_id=student.user_id)

    return render(
        request,
        "main/admin_student_form.html",
        {
            "user": user,
            "student": student,
            "form": info_form,
            "enrollment_form": enrollment_form,
            "locked_enrollments": enrollment_form.locked,
            "gpa": student_gpa(student),
        },
    )


# --------------------------------------------------------------------------
# Grades and attendance (Student -> Course -> edit)
# --------------------------------------------------------------------------

def _enrollment_for(student, enrollment_id):
    if not str(enrollment_id).isdigit():
        raise Http404("Unknown enrollment.")
    return get_object_or_404(
        Enrollment.objects.select_related("course", "student").exclude(
            status=Enrollment.Status.DROPPED
        ),
        pk=int(enrollment_id),
        student=student,
    )


@administrator_required
def admin_grades(request, user):
    context = {"user": user, "query": request.GET.get("q", "")}
    student_id = request.GET.get("student", "")
    if not student_id:
        context["students"] = _students(context["query"])
        return render(request, "main/admin_grades.html", context)

    student = _get_student(student_id)
    context["student"] = student
    enrollment_id = request.GET.get("enrollment", "")
    if not enrollment_id:
        context["enrollments"] = (
            student.enrollments.exclude(status=Enrollment.Status.DROPPED)
            .select_related("course")
            .order_by("course__course_code")
        )
        return render(request, "main/admin_grades.html", context)

    enrollment = _enrollment_for(student, enrollment_id)
    if request.method == "POST":
        form = GradeForm(request.POST)
        if form.is_valid():
            enrollment.apply_grade(form.cleaned_data["grade"])
            gpa = student_gpa(student)
            messages.success(
                request,
                f"Grade saved for {student.full_name} in {enrollment.course.course_code}: "
                f"{enrollment.status}. Cumulative GPA is now "
                f"{gpa if gpa is not None else 'not available'}.",
            )
            return redirect(
                f"{request.path}?student={student.user_id}&enrollment={enrollment.pk}"
            )
    else:
        form = GradeForm(initial={"grade": enrollment.grade})
    context.update(
        {
            "enrollment": enrollment,
            "form": form,
            "gpa": student_gpa(student),
            "pass_mark": Enrollment.PASS_MARK,
        }
    )
    return render(request, "main/admin_grades.html", context)


@administrator_required
def admin_attendance(request, user):
    context = {"user": user, "query": request.GET.get("q", "")}
    student_id = request.GET.get("student", "")
    if not student_id:
        context["students"] = _students(context["query"])
        return render(request, "main/admin_attendance.html", context)

    student = _get_student(student_id)
    context["student"] = student
    enrollment_id = request.GET.get("enrollment", "")
    if not enrollment_id:
        context["enrollments"] = (
            student.enrollments.exclude(status=Enrollment.Status.DROPPED)
            .select_related("course")
            .order_by("course__course_code")
        )
        return render(request, "main/admin_attendance.html", context)

    enrollment = _enrollment_for(student, enrollment_id)
    if request.method == "POST":
        form = AttendanceForm(request.POST)
        if form.is_valid():
            record, created = Attendance.objects.update_or_create(
                enrollment=enrollment,
                date=form.cleaned_data["date"],
                defaults={"status": form.cleaned_data["status"]},
            )
            messages.success(
                request,
                f"Attendance for {student.full_name} in {enrollment.course.course_code} on "
                f"{record.date:%B %d, %Y} was {'recorded' if created else 'updated'} "
                f"as {record.status}.",
            )
            return redirect(
                f"{request.path}?student={student.user_id}&enrollment={enrollment.pk}"
            )
    else:
        form = AttendanceForm(
            initial={"date": timezone.localdate(), "status": Attendance.Status.PRESENT}
        )
    records = enrollment.attendance_records.order_by("-date")
    counts = {
        label: records.filter(status=value).count()
        for value, label in Attendance.Status.choices
    }
    context.update(
        {"enrollment": enrollment, "form": form, "records": records, "counts": counts}
    )
    return render(request, "main/admin_attendance.html", context)


# --------------------------------------------------------------------------
# Course availability per academic year
# --------------------------------------------------------------------------

@administrator_required
def admin_offerings(request, user):
    year_param = request.GET.get("year", request.POST.get("year", ""))
    valid_years = [year for year, _ in ACADEMIC_YEAR_CHOICES]
    year = int(year_param) if year_param.isdigit() and int(year_param) in valid_years else None

    form = None
    if year is not None:
        if request.method == "POST":
            form = OfferingsForm(year, request.POST)
            if form.is_valid():
                count = form.save()
                messages.success(
                    request,
                    f"Year {year} now has {count} available course(s). "
                    "Students in that year see the change immediately.",
                )
                return redirect(f"{reverse('admin_offerings')}?year={year}")
        else:
            form = OfferingsForm(year)

    counts = {
        row["academic_year"]: row["total"]
        for row in CourseOffering.objects.values("academic_year").annotate(total=Count("pk"))
    }
    years = [
        {"number": number, "label": label, "count": counts.get(number, 0)}
        for number, label in ACADEMIC_YEAR_CHOICES
    ]
    return render(
        request,
        "main/admin_offerings.html",
        {"user": user, "years": years, "year": year, "form": form},
    )


# --------------------------------------------------------------------------
# Class timetable
# --------------------------------------------------------------------------

@administrator_required
def admin_timetable(request, user):
    query = request.GET.get("q", "").strip()
    meetings = ClassSchedule.objects.select_related("course")
    if query:
        meetings = meetings.filter(
            Q(course__course_code__icontains=query)
            | Q(course__course_name__icontains=query)
            | Q(instructor__icontains=query)
            | Q(location__icontains=query)
        )
    return render(
        request,
        "main/admin_timetable.html",
        {"user": user, "meetings": meetings, "query": query},
    )


@administrator_required
def admin_timetable_edit(request, user, schedule_id=None):
    meeting = get_object_or_404(ClassSchedule, pk=schedule_id) if schedule_id else None
    if request.method == "POST":
        form = ClassScheduleForm(request.POST, instance=meeting)
        if form.is_valid():
            saved = form.save()
            messages.success(
                request,
                f"The {saved.course.course_code} class was "
                f"{'updated' if meeting else 'added'} on the timetable. "
                "Registered students see it on their Schedule page.",
            )
            return redirect("admin_timetable")
    else:
        form = ClassScheduleForm(instance=meeting)
    return render(
        request,
        "main/admin_timetable_form.html",
        {"user": user, "form": form, "meeting": meeting},
    )


@administrator_required
def admin_timetable_delete(request, user, schedule_id):
    meeting = get_object_or_404(ClassSchedule.objects.select_related("course"), pk=schedule_id)
    if request.method == "POST":
        meeting.delete()
        messages.success(request, "The class was removed from the timetable.")
        return redirect("admin_timetable")
    return render(
        request,
        "main/admin_confirm_delete.html",
        {
            "user": user,
            "page_name": "Delete Class",
            "heading": "Remove this class from the timetable?",
            "object_label": f"{meeting.course.course_code} - {meeting.get_weekday_display()} "
                            f"{meeting.start_time:%H:%M}-{meeting.end_time:%H:%M}",
            "warning": "Students will no longer see it on their Schedule page.",
            "cancel_url": "admin_timetable",
        },
    )


# --------------------------------------------------------------------------
# Exam schedule
# --------------------------------------------------------------------------

@administrator_required
def admin_exams(request, user):
    return render(
        request,
        "main/admin_exams.html",
        {"user": user, "exams": Exam.objects.select_related("course")},
    )


@administrator_required
def admin_exam_edit(request, user, exam_id=None):
    exam = get_object_or_404(Exam, pk=exam_id) if exam_id else None
    if request.method == "POST":
        form = ExamForm(request.POST, instance=exam)
        if form.is_valid():
            saved = form.save()
            messages.success(
                request,
                f"The {saved.course.course_code} exam was {'updated' if exam else 'added'}. "
                "Registered students see it on their Exam Schedule page.",
            )
            return redirect("admin_exams")
    else:
        form = ExamForm(instance=exam)
    return render(
        request,
        "main/admin_exam_form.html",
        {"user": user, "form": form, "exam": exam},
    )


@administrator_required
def admin_exam_delete(request, user, exam_id):
    exam = get_object_or_404(Exam.objects.select_related("course"), pk=exam_id)
    if request.method == "POST":
        exam.delete()
        messages.success(request, "The exam was removed from the schedule.")
        return redirect("admin_exams")
    return render(
        request,
        "main/admin_confirm_delete.html",
        {
            "user": user,
            "page_name": "Delete Exam",
            "heading": "Remove this exam?",
            "object_label": f"{exam.course.course_code} - {exam.exam_date:%b %d, %Y}",
            "warning": "Students will no longer see it on their Exam Schedule page.",
            "cancel_url": "admin_exams",
        },
    )
