from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, Optional, Tuple

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models.query import QuerySet
from django.utils import timezone

from apps.accounts.models import User
from common.enums import OrganizationInvitationStatusChoice, OrganizationRoleChoice
from .models import (
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationSubscription,
)

INVITABLE_ROLES = (
    OrganizationRoleChoice.ADMIN,
    OrganizationRoleChoice.MEMBER,
    OrganizationRoleChoice.VIEWER,
)
MANAGER_ROLES = (OrganizationRoleChoice.OWNER, OrganizationRoleChoice.ADMIN)


class TeamServiceError(ValueError):
    """A team operation failed because of a validation or quota rule."""


@dataclass
class TeamInviteResult:
    status: str
    member: Optional[OrganizationMember]
    invitation: Optional[OrganizationInvitation]
    email_sent: bool


def starter_subscription_defaults() -> Dict[str, Any]:
    return {
        "plan_name": "Starter Plan",
        "status": "active",
        "billing_cycle": "monthly",
        "max_messages": 10000,
        "max_team_members": 5,
        "max_connected_accounts": 1,
        "renews_at": timezone.now() + timedelta(days=30),
    }


def ensure_organization_subscription(organization: Organization) -> OrganizationSubscription:
    subscription, _ = OrganizationSubscription.objects.get_or_create(
        organization=organization,
        defaults=starter_subscription_defaults(),
    )
    return subscription


def create_default_organization_for_user(user: User) -> Tuple[Organization, OrganizationMember]:
    """Create the user's initial organization once, including owner membership and subscription."""
    existing_membership = (
        OrganizationMember.objects.filter(user=user, role=OrganizationRoleChoice.OWNER)
        .select_related("organization")
        .first()
    )
    if existing_membership:
        ensure_organization_subscription(existing_membership.organization)
        return existing_membership.organization, existing_membership

    existing_org = Organization.objects.filter(owner=user).first()
    if existing_org:
        member, _ = OrganizationMember.objects.get_or_create(
            organization=existing_org,
            user=user,
            defaults={"role": OrganizationRoleChoice.OWNER},
        )
        ensure_organization_subscription(existing_org)
        return existing_org, member

    display_name = user.full_name or user.email.split("@")[0]
    organization = Organization.objects.create(
        name=f"{display_name}'s Organization",
        owner=user,
    )
    member = OrganizationMember.objects.create(
        organization=organization,
        user=user,
        role=OrganizationRoleChoice.OWNER,
    )
    ensure_organization_subscription(organization)
    return organization, member


def get_user_organization(user: User) -> Optional[Organization]:
    """Return the user's newest owned organization, or their first membership."""
    owner_membership = (
        OrganizationMember.objects.filter(user=user, role=OrganizationRoleChoice.OWNER)
        .select_related("organization")
        .first()
    )
    if owner_membership:
        return owner_membership.organization

    any_membership = (
        OrganizationMember.objects.filter(user=user)
        .select_related("organization")
        .first()
    )
    if any_membership:
        return any_membership.organization

    if user.is_active:
        organization, _ = create_default_organization_for_user(user)
        return organization
    return None


def can_manage_organization(user: User, organization: Organization) -> bool:
    if organization.owner_id == user.id:
        return True
    return organization.members.filter(user=user, role__in=MANAGER_ROLES).exists()


def pending_invitations(organization: Organization) -> QuerySet[OrganizationInvitation]:
    return organization.invitations.filter(
        status=OrganizationInvitationStatusChoice.PENDING,
        expires_at__gt=timezone.now(),
    )


def get_team_seat_usage(organization: Organization) -> int:
    """Active members and unexpired pending invitations each reserve one seat."""
    return organization.members.count() + pending_invitations(organization).count()


def ensure_team_seat_available(organization: Organization) -> None:
    subscription = ensure_organization_subscription(organization)
    if get_team_seat_usage(organization) >= subscription.max_team_members:
        raise TeamServiceError(
            f"Team member limit reached ({subscription.max_team_members} seats). "
            "Upgrade the plan or remove a member or pending invitation first."
        )


def validate_invitable_role(role: str) -> str:
    normalized_role = role.upper()
    if normalized_role not in INVITABLE_ROLES:
        raise TeamServiceError("Role must be admin, member, or viewer. Owner cannot be assigned.")
    return normalized_role


def _send_team_email(subject: str, message: str, recipient: str) -> bool:
    if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
        return False
    try:
        return bool(
            send_mail(
                subject,
                message,
                settings.DEFAULT_FROM_EMAIL,
                [recipient],
                fail_silently=True,
            )
        )
    except Exception:
        return False


def send_invitation_email(invitation: OrganizationInvitation) -> bool:
    frontend_url = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173")
    inviter = invitation.invited_by.full_name if invitation.invited_by else "A workspace manager"
    return _send_team_email(
        f"You are invited to {invitation.organization.name}",
        (
            f"{inviter} invited you to join {invitation.organization.name} as "
            f"{invitation.role.lower()}.\n\n"
            f"Create an account or sign in with {invitation.email} at {frontend_url}.\n"
            "If you create a new account, the organization is added automatically after "
            "you verify this email address.\n\n"
            f"This invitation expires on {invitation.expires_at:%Y-%m-%d}."
        ),
        invitation.email,
    )


def send_member_added_email(member: OrganizationMember) -> bool:
    frontend_url = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:5173")
    return _send_team_email(
        f"You now have access to {member.organization.name}",
        (
            f"You have been added to {member.organization.name} as {member.role.lower()}.\n"
            f"Sign in with {member.user.email} at {frontend_url} to manage the organization."
        ),
        member.user.email,
    )


def invite_user_to_organization(
    organization: Organization,
    email: str,
    role: str,
    invited_by: User,
) -> TeamInviteResult:
    """Add an active user immediately or create a pending invite for a future user."""
    normalized_email = email.strip().lower()
    normalized_role = validate_invitable_role(role)

    if organization.members.filter(user__email__iexact=normalized_email).exists():
        raise TeamServiceError("This user is already a member of the organization.")

    existing_invitation = organization.invitations.filter(
        email=normalized_email,
        status=OrganizationInvitationStatusChoice.PENDING,
    ).first()
    if existing_invitation:
        if existing_invitation.expires_at > timezone.now():
            raise TeamServiceError("A pending invitation already exists for this email address.")
        existing_invitation.delete()

    invited_user = User.objects.filter(email__iexact=normalized_email, is_active=True).first()
    member: Optional[OrganizationMember] = None
    invitation: Optional[OrganizationInvitation] = None

    with transaction.atomic():
        locked_organization = Organization.objects.select_for_update().get(id=organization.id)
        ensure_team_seat_available(locked_organization)

        if invited_user:
            member = OrganizationMember.objects.create(
                organization=locked_organization,
                user=invited_user,
                role=normalized_role,
            )
            OrganizationInvitation.objects.filter(
                organization=locked_organization,
                email=normalized_email,
                status=OrganizationInvitationStatusChoice.PENDING,
            ).update(
                status=OrganizationInvitationStatusChoice.ACCEPTED,
                accepted_by=invited_user,
                accepted_at=timezone.now(),
            )
        else:
            invitation = OrganizationInvitation.objects.create(
                organization=locked_organization,
                email=normalized_email,
                role=normalized_role,
                invited_by=invited_by,
            )

    if invited_user:
        return TeamInviteResult(
            status="active",
            member=member,
            invitation=None,
            email_sent=send_member_added_email(member),
        )

    return TeamInviteResult(
        status="invited",
        member=None,
        invitation=invitation,
        email_sent=send_invitation_email(invitation),
    )


def accept_pending_invitations_for_user(user: User) -> int:
    """Turn verified pending invitations into memberships after email activation."""
    invitation_ids = list(
        OrganizationInvitation.objects.filter(
            email__iexact=user.email,
            status=OrganizationInvitationStatusChoice.PENDING,
            expires_at__gt=timezone.now(),
        ).values_list("id", flat=True)
    )
    accepted_count = 0

    for invitation_id in invitation_ids:
        with transaction.atomic():
            invitation = (
                OrganizationInvitation.objects.select_for_update()
                .select_related("organization")
                .get(id=invitation_id)
            )
            if invitation.status != OrganizationInvitationStatusChoice.PENDING:
                continue

            OrganizationMember.objects.get_or_create(
                organization=invitation.organization,
                user=user,
                defaults={"role": invitation.role},
            )
            invitation.status = OrganizationInvitationStatusChoice.ACCEPTED
            invitation.accepted_by = user
            invitation.accepted_at = timezone.now()
            invitation.save(update_fields=("status", "accepted_by", "accepted_at", "updated_at"))
            accepted_count += 1

    return accepted_count


def validate_member_change(member: OrganizationMember) -> None:
    if member.role == OrganizationRoleChoice.OWNER or member.organization.owner_id == member.user_id:
        raise TeamServiceError("The organization owner cannot be changed or removed.")


def update_member_role(member: OrganizationMember, role: str) -> OrganizationMember:
    validate_member_change(member)
    member.role = validate_invitable_role(role)
    member.save(update_fields=("role", "updated_at"))
    return member


def remove_member(member: OrganizationMember) -> None:
    validate_member_change(member)
    member.delete()


def cancel_invitation(invitation: OrganizationInvitation) -> None:
    if invitation.status != OrganizationInvitationStatusChoice.PENDING:
        raise TeamServiceError("Only a pending invitation can be cancelled.")
    invitation.delete()


def resend_invitation(invitation: OrganizationInvitation) -> bool:
    if invitation.status != OrganizationInvitationStatusChoice.PENDING:
        raise TeamServiceError("Only a pending invitation can be resent.")
    invitation.expires_at = timezone.now() + timedelta(days=14)
    invitation.save(update_fields=("expires_at", "updated_at"))
    return send_invitation_email(invitation)
