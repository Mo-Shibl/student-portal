import logging
import secrets
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from smtplib import SMTPException

from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import (
    Announcement,
    ClassSchedule,
    Enrollment,
    Exam,
    PasswordOTP,
    StudentRequest,
    User,
)


logger = logging.getLogger(__name__)


def role_selection(request):
    return render(request, "main/role_selection.html")


def _login(request, role, id_field, template_name, destination):
    error = None
    if request.method == "POST":
        user_id = request.POST.get(id_field, "").strip()
        password = request.POST.get("password", "")
        user = User.objects.filter(user_id=user_id, role=role).first()
        if user and user.check_password(password):
            request.session.flush()
            request.session["portal_user_id"] = user.user_id
            request.session["portal_role"] = user.role
            if role == User.Role.STUDENT and user.first_login:
                return redirect("student_first_login")
            return redirect(destination)
        error = "Invalid ID or password."

    return render(request, template_name, {"error": error})


def student_login(request):
    return _login(
        request,
        User.Role.STUDENT,
        "university_id",
        "main/student_login.html",
        "student_home",
    )


def administrator_login(request):
    return _login(
        request,
        User.Role.ADMINISTRATOR,
        "admin_id",
        "main/administrator_login.html",
        "administrator_home",
    )


def _session_user(request, role):
    user_id = request.session.get("portal_user_id")
    if not user_id or request.session.get("portal_role") != role:
        return None

    try:
        user = User.objects.get(user_id=user_id, role=role)
    except User.DoesNotExist:
        request.session.flush()
        return None
    return user


def _authenticated_page(request, role, template_name):
    user = _session_user(request, role)
    if user is None:
        return redirect("student_login" if role == User.Role.STUDENT else "administrator_login")
    if role == User.Role.STUDENT and user.first_login:
        return redirect("student_first_login")
    return render(request, template_name, {"user": user})


def student_home(request):
    return _authenticated_page(request, User.Role.STUDENT, "main/student_home.html")


def administrator_home(request):
    return _authenticated_page(
        request,
        User.Role.ADMINISTRATOR,
        "main/administrator_home.html",
    )


def _issue_password_otp(user):
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        PasswordOTP.objects.filter(user=user, used=False).update(used=True)
        otp = PasswordOTP(
            user=user,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        otp.set_code(code)
        otp.save()
    sent_count = send_mail(
        subject="Northbridge University password change code",
        message=f"Your password change code is {code}. It expires in 5 minutes.",
        from_email=None,
        recipient_list=[user.email],
        fail_silently=False,
    )
    if sent_count != 1:
        raise SMTPException("The OTP email was not accepted by the email backend.")


def student_first_login(request):
    user = _session_user(request, User.Role.STUDENT)
    if user is None:
        return redirect("student_login")
    if not user.first_login:
        return redirect("student_home")

    error = None
    if request.method == "POST":
        new_password = request.POST.get("new_password", "")
        confirm_password = request.POST.get("confirm_password", "")
        if new_password != confirm_password:
            error = "The passwords do not match."
        else:
            try:
                validate_password(new_password, user)
            except ValidationError as validation_error:
                error = " ".join(validation_error.messages)
            else:
                user.set_password(new_password)
                user.first_login = False
                user.save(update_fields=["password_hash", "first_login"])
                return redirect("student_home")

    return render(request, "main/student_first_login.html", {"error": error})


def password_change_request(request):
    error = None
    if request.method == "POST":
        request.session.pop("pending_password_reset_user_id", None)
        request.session.pop("verified_password_reset_user_id", None)
        request.session.pop("authenticated_password_change_user_id", None)
        user_id = request.POST.get("university_id", "").strip()
        user = User.objects.filter(user_id=user_id, role=User.Role.STUDENT).first()
        if user is None:
            request.session["pending_password_reset_user_id"] = user_id
            return redirect("verify_password_otp")
        else:
            try:
                _issue_password_otp(user)
            except (SMTPException, OSError, DatabaseError):
                logger.exception("Could not create or send a student password OTP.")
                error = "We couldn't send a verification code. Please try again later."
            else:
                request.session["pending_password_reset_user_id"] = user.user_id
                return redirect("verify_password_otp")

    return render(
        request,
        "main/password_change_request.html",
        {"error": error},
    )


def authenticated_password_change(request):
    role = request.session.get("portal_role")
    if role not in (User.Role.STUDENT, User.Role.ADMINISTRATOR):
        return redirect("student_login")
    user = _session_user(request, role)
    if user is None:
        return redirect("student_login" if role == User.Role.STUDENT else "administrator_login")
    if request.method == "POST":
        request.session.pop("pending_password_reset_user_id", None)
        request.session.pop("verified_password_reset_user_id", None)
        request.session.pop("authenticated_password_change_user_id", None)
        try:
            _issue_password_otp(user)
        except (SMTPException, OSError, DatabaseError):
            logger.exception("Could not create or send an authenticated password OTP.")
            error = "We couldn't send a verification code. Please try again later."
        else:
            request.session.pop("verified_password_reset_user_id", None)
            request.session["pending_password_reset_user_id"] = user.user_id
            request.session["authenticated_password_change_user_id"] = user.user_id
            return redirect("verify_password_otp")
    else:
        error = None

    return render(
        request,
        "main/password_change_request.html",
        {"error": error, "authenticated_change": True, "user": user},
    )


def verify_password_otp(request):
    user_id = request.session.get("pending_password_reset_user_id")
    if not user_id:
        return redirect("password_change_request")

    error = None
    if request.method == "POST":
        code = request.POST.get("otp", "").strip()
        otp = (
            PasswordOTP.objects.filter(
                user_id=user_id,
                used=False,
                expires_at__gt=timezone.now(),
            )
            .order_by("-created_at")
            .first()
        )
        if otp is None or not otp.verify_code(code):
            error = "The verification code is invalid or expired."
        else:
            otp.used = True
            otp.save(update_fields=["used"])
            request.session["verified_password_reset_user_id"] = user_id
            request.session.pop("pending_password_reset_user_id", None)
            return redirect("reset_student_password")

    return render(
        request,
        "main/verify_password_otp.html",
        {
            "error": error,
            "authenticated_change": bool(
                request.session.get("authenticated_password_change_user_id")
            ),
        },
    )


def reset_student_password(request):
    user_id = request.session.get("verified_password_reset_user_id")
    if not user_id:
        return redirect("password_change_request")

    authenticated_change_user_id = request.session.get(
        "authenticated_password_change_user_id"
    )
    if authenticated_change_user_id:
        role = request.session.get("portal_role")
        user = _session_user(request, role) if role in (
            User.Role.STUDENT,
            User.Role.ADMINISTRATOR,
        ) else None
        if (
            user is None
            or user.user_id != authenticated_change_user_id
            or user_id != authenticated_change_user_id
        ):
            request.session.pop("verified_password_reset_user_id", None)
            request.session.pop("authenticated_password_change_user_id", None)
            return redirect("password_change_request")
    else:
        user = get_object_or_404(User, user_id=user_id, role=User.Role.STUDENT)
    error = None
    if request.method == "POST":
        new_password = request.POST.get("new_password", "")
        confirm_password = request.POST.get("confirm_password", "")
        if new_password != confirm_password:
            error = "The passwords do not match."
        else:
            try:
                validate_password(new_password, user)
            except ValidationError as validation_error:
                error = " ".join(validation_error.messages)
            else:
                user.set_password(new_password)
                update_fields = ["password_hash"]
                if user.role == User.Role.STUDENT and user.first_login:
                    user.first_login = False
                    update_fields.append("first_login")
                user.save(update_fields=update_fields)
                request.session.pop("verified_password_reset_user_id", None)
                if authenticated_change_user_id:
                    request.session.pop("authenticated_password_change_user_id", None)
                    return redirect(
                        "student_home"
                        if user.role == User.Role.STUDENT
                        else "administrator_home"
                    )
                return redirect("password_updated")

    return render(
        request,
        "main/reset_student_password.html",
        {"error": error, "authenticated_change": bool(authenticated_change_user_id)},
    )


def _student_page_user(request):
    user = _session_user(request, User.Role.STUDENT)
    if user is None:
        return None
    if user.first_login:
        return redirect("student_first_login")
    return user


def student_request(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    error = None
    form_data = {"request_type": "", "subject": "", "details": ""}
    if request.method == "POST":
        form_data = {
            "request_type": request.POST.get("request_type", ""),
            "subject": request.POST.get("subject", "").strip(),
            "details": request.POST.get("details", "").strip(),
        }
        submission = StudentRequest(student=user, **form_data)
        try:
            submission.full_clean()
        except ValidationError as validation_error:
            error = " ".join(
                message
                for field_errors in validation_error.message_dict.values()
                for message in field_errors
            )
        else:
            submission.save()
            messages.success(request, "Your submission has been sent to Student Affairs.")
            return redirect("student_request")

    return render(
        request,
        "main/student_request.html",
        {
            "user": user,
            "error": error,
            "form_data": form_data,
            "request_types": StudentRequest.Type.choices,
        },
    )


def _graded_enrollments(user):
    return list(
        Enrollment.objects.filter(student=user, grade__isnull=False)
        .exclude(status=Enrollment.Status.DROPPED)
        .select_related("course")
        .order_by("course__course_code")
    )


def _gpa_points(score):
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


def _calculate_gpa(enrollments):
    weighted_points = Decimal("0")
    total_credits = 0
    for enrollment in enrollments:
        points = _gpa_points(enrollment.grade)
        enrollment.gpa_points = points
        weighted_points += points * enrollment.course.credit_hours
        total_credits += enrollment.course.credit_hours
    if not total_credits:
        return None
    return (weighted_points / total_credits).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def student_grades(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    enrollments = _graded_enrollments(user)
    gpa = _calculate_gpa(enrollments)

    return render(
        request,
        "main/student_grades.html",
        {"user": user, "enrollments": enrollments, "gpa": gpa},
    )


def student_exam_schedule(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    exams = (
        Exam.objects.filter(
            course__enrollments__student=user,
            course__enrollments__status=Enrollment.Status.REGISTERED,
        )
        .select_related("course")
        .distinct()
    )
    return render(
        request,
        "main/student_exam_schedule.html",
        {"user": user, "exams": exams},
    )


def student_announcements(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    announcements = Announcement.objects.select_related("admin").order_by("-created_at")
    return render(
        request,
        "main/student_announcements.html",
        {"user": user, "announcements": announcements},
    )


def student_weekly_schedule(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    schedule = (
        ClassSchedule.objects.filter(
            course__enrollments__student=user,
            course__enrollments__status=Enrollment.Status.REGISTERED,
        )
        .select_related("course")
        .distinct()
    )
    return render(
        request,
        "main/student_schedule.html",
        {"user": user, "schedule": schedule},
    )


def student_profile(request):
    user = _student_page_user(request)
    if user is None:
        return redirect("student_login")
    if not isinstance(user, User):
        return user

    error = None
    form_data = {"full_name": user.full_name, "phone": user.phone}
    if request.method == "POST":
        saved_full_name = user.full_name
        saved_phone = user.phone
        form_data = {
            "full_name": request.POST.get("full_name", "").strip(),
            "phone": request.POST.get("phone", "").strip(),
        }
        user.full_name = form_data["full_name"]
        user.phone = form_data["phone"]
        try:
            user.full_clean()
        except ValidationError as validation_error:
            error = " ".join(
                message
                for field_errors in validation_error.message_dict.values()
                for message in field_errors
            )
            user.full_name = saved_full_name
            user.phone = saved_phone
        else:
            user.save(update_fields=["full_name", "phone"])
            messages.success(request, "Your profile has been updated.")
            return redirect("student_profile")

    enrollments = _graded_enrollments(user)
    return render(
        request,
        "main/student_profile.html",
        {
            "user": user,
            "form_data": form_data,
            "error": error,
            "gpa": _calculate_gpa(enrollments),
        },
    )


def password_updated(request):
    return render(request, "main/password_updated.html")


@require_POST
def portal_logout(request):
    request.session.flush()
    return redirect("role_selection")
