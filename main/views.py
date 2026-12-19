import logging
import secrets
from datetime import timedelta
from smtplib import SMTPException

from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import BadHeaderError, send_mail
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
from .forms import StudentProfileForm
from .services import calculate_gpa as _calculate_gpa
from .services import graded_enrollments as _graded_enrollments
from .services import gpa_points as _gpa_points  # noqa: F401  (kept for compatibility)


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
    user = _session_user(request, User.Role.STUDENT)
    if user is None:
        return redirect("student_login")
    if user.first_login:
        return redirect("student_first_login")
    return render(
        request,
        "main/student_home.html",
        {"user": user},
    )


def administrator_home(request):
    return _authenticated_page(
        request,
        User.Role.ADMINISTRATOR,
        "main/administrator_home.html",
    )


OTP_SEND_ERROR = (
    "We couldn't send the verification code to your email. "
    "Please try again later or contact the administration."
)


def _mask_email(email):
    local, _, domain = email.partition("@")
    if len(local) <= 2:
        masked = local[:1] + "*" * max(len(local) - 1, 0)
    else:
        masked = local[:2] + "*" * (len(local) - 2)
    return f"{masked}@{domain}"


def _issue_password_otp(user):
    """Create an OTP and email it to the user's registered address.

    The code only ever leaves the server inside that email. If the email is
    not accepted for delivery, the new code is discarded (and the user's
    previous valid code is left untouched) and an exception is raised.
    """
    code = f"{secrets.randbelow(1_000_000):06d}"
    otp = PasswordOTP(user=user, expires_at=timezone.now() + timedelta(minutes=5))
    otp.set_code(code)
    otp.save()
    try:
        sent_count = send_mail(
            subject="Northbridge University one-time password",
            message=(
                f"Hello {user.full_name},\n\n"
                f"Your one-time password is {code}. It expires in 5 minutes "
                "and can be used once.\n\n"
                "If you did not request it, ignore this email and do not share the code."
            ),
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
        if sent_count != 1:
            raise SMTPException("The OTP email was not accepted by the email backend.")
    except Exception:
        otp.delete()
        raise
    PasswordOTP.objects.filter(user=user, used=False).exclude(pk=otp.pk).update(used=True)


OTP_DELIVERY_ERRORS = (SMTPException, OSError, BadHeaderError, DatabaseError)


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
                messages.success(request, "Your password has been updated.")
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
            error = "No student account was found with that ID."
        else:
            try:
                _issue_password_otp(user)
            except OTP_DELIVERY_ERRORS:
                logger.exception("Could not create or send a student password OTP.")
                error = OTP_SEND_ERROR
            else:
                request.session["pending_password_reset_user_id"] = user.user_id
                messages.success(
                    request,
                    f"A one-time password has been sent to {_mask_email(user.email)}. "
                    "Check your email.",
                )
                return redirect("verify_password_otp")

    return render(
        request,
        "main/password_change_request.html",
        {"error": error},
    )


def authenticated_password_change(request):
    if request.session.get("portal_role") == User.Role.ADMINISTRATOR:
        return redirect("administrator_home")  # administrators have no change-password page
    user = _session_user(request, User.Role.STUDENT)
    if user is None:
        return redirect("student_login")
    if request.method == "POST":
        request.session.pop("pending_password_reset_user_id", None)
        request.session.pop("verified_password_reset_user_id", None)
        request.session.pop("authenticated_password_change_user_id", None)
        try:
            _issue_password_otp(user)
        except OTP_DELIVERY_ERRORS:
            logger.exception("Could not create or send an authenticated password OTP.")
            error = OTP_SEND_ERROR
        else:
            request.session.pop("verified_password_reset_user_id", None)
            request.session["pending_password_reset_user_id"] = user.user_id
            request.session["authenticated_password_change_user_id"] = user.user_id
            messages.success(
                request,
                f"A one-time password has been sent to {_mask_email(user.email)}. "
                "Check your email.",
            )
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
                    messages.success(request, "Your password has been updated.")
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
            "submissions": StudentRequest.objects.filter(student=user).order_by(
                "-created_at"
            ),
        },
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

    form = StudentProfileForm(instance=user)
    if request.method == "POST":
        old_picture = user.profile_picture.name if user.profile_picture else None
        form = StudentProfileForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            user = form.save(commit=False)
            if form.cleaned_data["remove_profile_picture"]:
                user.profile_picture = None
            user.save()
            new_picture = user.profile_picture.name if user.profile_picture else None
            if old_picture and old_picture != new_picture:
                user.profile_picture.storage.delete(old_picture)
            messages.success(request, "Your profile information was updated.")
            return redirect("student_profile")

    enrollments = _graded_enrollments(user)
    return render(
        request,
        "main/student_profile.html",
        {
            "user": user,
            "form": form,
            "gpa": _calculate_gpa(enrollments),
            "graded_count": len(enrollments),
        },
    )


def password_updated(request):
    return render(request, "main/password_updated.html")


@require_POST
def portal_logout(request):
    request.session.flush()
    return redirect("role_selection")
