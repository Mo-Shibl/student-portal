from django.core.exceptions import ValidationError


PASSWORD_REQUIREMENTS_MESSAGE = (
    "Password must be at least 8 characters long and include an uppercase letter, "
    "a lowercase letter, a number, and a symbol (such as #, @, or $)."
)


class PasswordComplexityValidator:
    def validate(self, password, user=None):
        has_uppercase = any(character.isupper() for character in password)
        has_lowercase = any(character.islower() for character in password)
        has_number = any(character.isdigit() for character in password)
        has_symbol = any(
            not character.isalnum() and not character.isspace()
            for character in password
        )

        if (
            len(password) < 8
            or not has_uppercase
            or not has_lowercase
            or not has_number
            or not has_symbol
        ):
            raise ValidationError(
                PASSWORD_REQUIREMENTS_MESSAGE,
                code="password_complexity",
            )

    def get_help_text(self):
        return PASSWORD_REQUIREMENTS_MESSAGE
