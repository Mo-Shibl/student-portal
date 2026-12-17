from django.urls import path

from . import views


urlpatterns = [
    path("", views.role_selection, name="role_selection"),
    path("student/login/", views.student_login, name="student_login"),
    path("administrator/login/", views.administrator_login, name="administrator_login"),
    path("student/home/", views.student_home, name="student_home"),
    path("administrator/home/", views.administrator_home, name="administrator_home"),
    path("student/requests/", views.student_request, name="student_request"),
    path("student/profile/", views.student_profile, name="student_profile"),
    path("student/grades/", views.student_grades, name="student_grades"),
    path("student/exams/", views.student_exam_schedule, name="student_exam_schedule"),
    path("student/announcements/", views.student_announcements, name="student_announcements"),
    path("student/schedule/", views.student_weekly_schedule, name="student_weekly_schedule"),
    path("student/first-login/", views.student_first_login, name="student_first_login"),
    path("student/password/change/", views.password_change_request, name="password_change_request"),
    path("password/change/", views.authenticated_password_change, name="authenticated_password_change"),
    path("student/password/verify/", views.verify_password_otp, name="verify_password_otp"),
    path("student/password/reset/", views.reset_student_password, name="reset_student_password"),
    path("student/password/updated/", views.password_updated, name="password_updated"),
    path("logout/", views.portal_logout, name="portal_logout"),
]
