from django.urls import path

from . import admin_views, views

urlpatterns = [
    path("", views.role_selection, name="role_selection"),
    path("student/login/", views.student_login, name="student_login"),
    path("administrator/login/", views.administrator_login, name="administrator_login"),
    path("student/home/", views.student_home, name="student_home"),
    path("administrator/home/", views.administrator_home, name="administrator_home"),
    path("student/requests/", views.student_request, name="student_request"),
    path("student/profile/", views.student_profile, name="student_profile"),
    path("student/courses/", views.student_courses, name="student_courses"),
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

    # Administrator services
    path("administrator/requests/", admin_views.admin_requests, name="admin_requests"),
    path("administrator/requests/<int:request_id>/decide/", admin_views.admin_request_decide, name="admin_request_decide"),
    path("administrator/announcements/", admin_views.admin_announcements, name="admin_announcements"),
    path("administrator/announcements/<int:announcement_id>/edit/", admin_views.admin_announcement_edit, name="admin_announcement_edit"),
    path("administrator/announcements/<int:announcement_id>/delete/", admin_views.admin_announcement_delete, name="admin_announcement_delete"),
    path("administrator/courses/", admin_views.admin_courses, name="admin_courses"),
    path("administrator/courses/add/", admin_views.admin_course_add, name="admin_course_add"),
    path("administrator/courses/<int:course_id>/edit/", admin_views.admin_course_edit, name="admin_course_edit"),
    path("administrator/courses/<int:course_id>/delete/", admin_views.admin_course_delete, name="admin_course_delete"),
    path("administrator/students/", admin_views.admin_students, name="admin_students"),
    path("administrator/students/add/", admin_views.admin_student_add, name="admin_student_add"),
    path("administrator/students/<str:student_id>/edit/", admin_views.admin_student_edit, name="admin_student_edit"),
    path("administrator/grades/", admin_views.admin_grades, name="admin_grades"),
    path("administrator/attendance/", admin_views.admin_attendance, name="admin_attendance"),
]
