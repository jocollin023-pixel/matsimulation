"""ORM-free password validators.

Django's ``UserAttributeSimilarityValidator`` reads ``user._meta`` (an ORM model
attribute) to name the matching field, which crashes for our plain user objects.
This subclass keeps Django's similarity logic and uses readable labels instead.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from django.contrib.auth.password_validation import (
    UserAttributeSimilarityValidator,
    exceeds_maximum_length_ratio,
)
from django.core.exceptions import ValidationError


class AttributeSimilarityValidator(UserAttributeSimilarityValidator):
    def validate(self, password, user=None):
        if not user:
            return
        password = password.lower()
        for attribute_name in self.user_attributes:
            value = getattr(user, attribute_name, None)
            if not value or not isinstance(value, str):
                continue
            value_lower = value.lower()
            for part in [*re.split(r"\W+", value_lower), value_lower]:
                if exceeds_maximum_length_ratio(password, self.max_similarity, part):
                    continue
                if (
                    SequenceMatcher(a=password, b=part).quick_ratio()
                    >= self.max_similarity
                ):
                    label = attribute_name.replace("_", " ")
                    raise ValidationError(
                        f"The password is too similar to the {label}.",
                        code="password_too_similar",
                    )
