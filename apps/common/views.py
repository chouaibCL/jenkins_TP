# apps/common/views.py
#
# Cross-app DRF view utilities.
#
# BaseServiceAPIView turns Django ValidationErrors raised from models or
# service layers into properly-formatted DRF 400 responses, so views can
# call services without wrapping every call in try/except.

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.views import APIView


class BaseServiceAPIView(APIView):
    """
    Converts Django ValidationError → DRF ValidationError for unified 400s.

    Service-layer functions raise django.core.exceptions.ValidationError.
    DRF only knows how to format its own ValidationError. This base view
    bridges the two so per-view try/except is unnecessary.
    """

    def handle_exception(self, exc):
        if isinstance(exc, DjangoValidationError):
            errors = getattr(exc, "message_dict", None) or exc.messages
            exc = DRFValidationError(detail=errors)
        return super().handle_exception(exc)
