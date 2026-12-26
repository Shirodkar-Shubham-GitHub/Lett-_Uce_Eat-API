from rest_framework import permissions


class IsOwnerOrAdmin(permissions.BasePermission):
    """
    Object-level permission allowing owners of an object or admins to access/edit it.
    """

    def has_object_permission(self, request, view, obj):
        if request.user and request.user.is_staff:
            return True
        user_field = getattr(obj, 'user', None) or getattr(obj, 'creator', None)
        return user_field == request.user


class IsSessionHost(permissions.BasePermission):
    """
    Allows access only to the host of the Split Bill session.
    """
    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        host = getattr(obj, 'host', None)
        if host is not None:
            return host == request.user
        if hasattr(obj, 'session'):
            return obj.session.host == request.user
        return False


class IsSessionParticipantOrHost(permissions.BasePermission):
    """
    Allows access to the session host or any assigned participant.
    """
    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        session = obj if hasattr(obj, 'contributions') else getattr(obj, 'session', None)
        if not session:
            return False
        if session.host == request.user:
            return True
        is_participant = session.contributions.filter(assigned_participant=request.user).exists()
        if is_participant:
            return True
        return session.payments.filter(actual_payer=request.user).exists()
