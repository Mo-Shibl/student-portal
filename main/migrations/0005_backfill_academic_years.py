from django.db import migrations


def backfill(apps, schema_editor):
    """Give existing students a year and open their current courses to it.

    Existing students become Year 1 (an administrator can change that), and
    every course a student is already enrolled in is offered to that
    student's year, so current registrations stay consistent with the new
    year-based course availability.
    """
    User = apps.get_model("main", "User")
    Enrollment = apps.get_model("main", "Enrollment")
    CourseOffering = apps.get_model("main", "CourseOffering")

    User.objects.filter(role="Student", academic_year__isnull=True).update(
        academic_year=1
    )
    pairs = set(
        Enrollment.objects.exclude(status="Dropped").values_list(
            "course_id", "student__academic_year"
        )
    )
    for course_id, year in pairs:
        if year:
            CourseOffering.objects.get_or_create(course_id=course_id, academic_year=year)


class Migration(migrations.Migration):
    dependencies = [("main", "0004_academic_years_offerings_profile_picture")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
