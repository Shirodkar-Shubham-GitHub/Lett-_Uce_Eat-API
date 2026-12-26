"""
Common shared module for permissions, pagination, exceptions, responses, validators, and utils.
"""
from .permissions import IsOwnerOrAdmin
from .pagination import StandardLimitOffsetPagination
from .exceptions import (
    ApplicationError,
    ValidationError,
    NotFoundError,
    ConflictError,
    PermissionDeniedError,
    PaymentError,
    BusinessRuleViolation,
)
from .responses import api_response
from .validators import PHONE_REGEX_VALIDATOR
from .utils import generate_test_image

__all__ = [
    'IsOwnerOrAdmin',
    'StandardLimitOffsetPagination',
    'ApplicationError',
    'ValidationError',
    'NotFoundError',
    'ConflictError',
    'PermissionDeniedError',
    'PaymentError',
    'BusinessRuleViolation',
    'api_response',
    'PHONE_REGEX_VALIDATOR',
    'generate_test_image',
]
