"""Grade, Pass/Fail and GPA rules shared by the student and administrator sides.

GPA is never stored: it is always calculated from the enrollments in the
database, so a grade, credit-hour or course change made by an administrator is
reflected immediately on every student page that shows a GPA.
"""

from decimal import Decimal, ROUND_HALF_UP

from .models import Enrollment


def graded_enrollments(user):
    return list(
        Enrollment.objects.filter(student=user, grade__isnull=False)
        .exclude(status=Enrollment.Status.DROPPED)
        .select_related("course")
        .order_by("course__course_code")
    )


def gpa_points(score):
    if score >= Decimal("93"):
        return Decimal("4.0")
    if score >= Decimal("90"):
        return Decimal("3.7")
    if score >= Decimal("87"):
        return Decimal("3.3")
    if score >= Decimal("83"):
        return Decimal("3.0")
    if score >= Decimal("80"):
        return Decimal("2.7")
    if score >= Decimal("77"):
        return Decimal("2.3")
    if score >= Decimal("73"):
        return Decimal("2.0")
    if score >= Decimal("60"):
        return Decimal("1.0")
    return Decimal("0.0")


def calculate_gpa(enrollments):
    weighted_points = Decimal("0")
    total_credits = 0
    for enrollment in enrollments:
        points = gpa_points(enrollment.grade)
        enrollment.gpa_points = points
        enrollment.result = (
            "Pass" if enrollment.grade >= Enrollment.PASS_MARK else "Fail"
        )
        weighted_points += points * enrollment.course.credit_hours
        total_credits += enrollment.course.credit_hours
    if not total_credits:
        return None
    return (weighted_points / total_credits).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def student_gpa(user):
    return calculate_gpa(graded_enrollments(user))


# --------------------------------------------------------------------------
# Course registration
# --------------------------------------------------------------------------

from django.db import transaction  # noqa: E402

from .models import ClassSchedule, Course  # noqa: E402


class RegistrationError(Exception):
    """A registration or drop request that the rules do not allow."""


def courses_for_year(academic_year):
    """Courses an administrator has opened to the given academic year."""
    if academic_year is None:
        return Course.objects.none()
    return Course.objects.filter(offerings__academic_year=academic_year).distinct()


def _meetings_overlap(first, second):
    return (
        first.weekday == second.weekday
        and first.start_time < second.end_time
        and second.start_time < first.end_time
    )


def _timetable_conflict(student, course):
    new_meetings = list(course.class_schedules.all())
    if not new_meetings:
        return None
    registered = ClassSchedule.objects.filter(
        course__enrollments__student=student,
        course__enrollments__status=Enrollment.Status.REGISTERED,
    ).exclude(course=course).select_related("course")
    for existing in registered:
        for meeting in new_meetings:
            if _meetings_overlap(existing, meeting):
                return existing.course
    return None


@transaction.atomic
def register_student(student, course_id):
    """Register ``student`` for a course open to their academic year.

    Enforces, on the server: the course is offered to the student's year, it
    is not already registered/completed, the prerequisite was passed, a seat
    is free and the class does not clash with an already registered class.
    """
    if student.academic_year is None:
        raise RegistrationError(
            "Your academic year has not been set yet. Please contact the administration."
        )
    # Lock the course row so two students cannot take the last seat together.
    course = (
        Course.objects.select_for_update()
        .filter(pk=course_id, offerings__academic_year=student.academic_year)
        .first()
    )
    if course is None:
        raise RegistrationError("That course is not available for your academic year.")

    current = Enrollment.objects.filter(student=student, course=course).first()
    if current is not None:
        if current.status == Enrollment.Status.REGISTERED:
            raise RegistrationError(f"You are already registered for {course.course_code}.")
        if current.status == Enrollment.Status.PASSED:
            raise RegistrationError(f"You have already passed {course.course_code}.")
        if current.status == Enrollment.Status.FAILED:
            raise RegistrationError(
                f"{course.course_code} has a recorded result. Contact the administration to retake it."
            )

    prerequisite = course.prerequisite_course
    if prerequisite and not Enrollment.objects.filter(
        student=student, course=prerequisite, status=Enrollment.Status.PASSED
    ).exists():
        raise RegistrationError(
            f"{course.course_code} requires {prerequisite.course_code} to be passed first."
        )
    if course.active_enrollment_count() >= course.capacity:
        raise RegistrationError(f"{course.course_code} is full.")
    clash = _timetable_conflict(student, course)
    if clash is not None:
        raise RegistrationError(
            f"{course.course_code} meets at the same time as {clash.course_code}."
        )

    if current is None:
        Enrollment.objects.create(student=student, course=course)
    else:  # previously dropped
        current.status = Enrollment.Status.REGISTERED
        current.grade = None
        current.save(update_fields=["status", "grade"])
    return course


@transaction.atomic
def drop_course(student, enrollment_id):
    enrollment = (
        Enrollment.objects.select_for_update()
        .select_related("course")
        .filter(pk=enrollment_id, student=student)
        .first()
    )
    if enrollment is None or enrollment.status != Enrollment.Status.REGISTERED:
        raise RegistrationError("That registration cannot be dropped.")
    if enrollment.grade is not None:
        raise RegistrationError("A course with a recorded grade cannot be dropped.")
    enrollment.status = Enrollment.Status.DROPPED
    enrollment.save(update_fields=["status"])
    return enrollment.course
