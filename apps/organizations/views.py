from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.generics import GenericAPIView, ListAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from common.enums import OrganizationInvitationStatusChoice
from .models import Organization, OrganizationInvitation, OrganizationMember
from .serializers import (
    OrganizationInvitationSerializer,
    OrganizationLogoUploadSerializer,
    OrganizationMemberRoleUpdateSerializer,
    OrganizationMemberSerializer,
    OrganizationSerializer,
    OrganizationListSerializer,
    OrganizationSubscriptionSerializer,
    TeamInviteSerializer,
)
from .services import (
    TeamServiceError,
    accept_pending_invitations_for_user,
    can_manage_organization,
    cancel_invitation,
    ensure_organization_subscription,
    get_user_organization,
    invite_user_to_organization,
    pending_invitations,
    remove_member,
    resend_invitation,
    update_member_role,
)
from common.enums import OrganizationRoleChoice


def manager_permission_error() -> Response:
    return Response(
        {"error": "Only organization owners and admins can perform this action."},
        status=status.HTTP_403_FORBIDDEN,
    )


class OrganizationAccessMixin:
    def get_organization(self, organization_id: UUID) -> Organization:
        return get_object_or_404(
            Organization.objects.filter(members__user=self.request.user).distinct(),
            id=organization_id,
        )


class OrganizationListCreateView(ListCreateAPIView):
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.request.method == "GET":
            return OrganizationListSerializer
        return OrganizationSerializer

    def get_queryset(self):
        return Organization.objects.filter(members__user=self.request.user).distinct()

    def perform_create(self, serializer) -> None:
        organization = serializer.save(owner=self.request.user)
        OrganizationMember.objects.get_or_create(
            organization=organization,
            user=self.request.user,
            defaults={"role": OrganizationRoleChoice.OWNER},
        )
        ensure_organization_subscription(organization)


class OrganizationDetailView(OrganizationAccessMixin, RetrieveUpdateDestroyAPIView):
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Organization.objects.filter(members__user=self.request.user).distinct()

    def update(self, request, *args, **kwargs) -> Response:
        organization = self.get_object()
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()
        return super().update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs) -> Response:
        organization = self.get_object()
        is_owner_member = organization.members.filter(
            user=request.user,
            role=OrganizationRoleChoice.OWNER,
        ).exists()
        if organization.owner != request.user and not is_owner_member:
            return Response(
                {"error": "Only the organization owner can delete this organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if organization.logo:
            organization.logo.delete(save=False)
        organization.delete()
        return Response(
            {"success": True, "message": "Organization has been permanently deleted."},
            status=status.HTTP_200_OK,
        )


class OrganizationLogoView(OrganizationAccessMixin, GenericAPIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk: UUID) -> Response:
        organization = self.get_organization(pk)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        serializer = OrganizationLogoUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        if organization.logo:
            organization.logo.delete(save=False)
        organization.logo = serializer.validated_data["logo"]
        organization.save(update_fields=["logo", "updated_at"])

        return Response(
            {"success": True, "logo_url": request.build_absolute_uri(organization.logo.url)},
            status=status.HTTP_200_OK,
        )

    def delete(self, request, pk: UUID) -> Response:
        organization = self.get_organization(pk)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        if organization.logo:
            organization.logo.delete(save=False)
            organization.logo = None
            organization.save(update_fields=["logo", "updated_at"])

        return Response(
            {"success": True, "message": "Logo removed successfully", "logo_url": None},
            status=status.HTTP_200_OK,
        )


class OrganizationSubscriptionView(OrganizationAccessMixin, GenericAPIView):
    serializer_class = OrganizationSubscriptionSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, pk: UUID) -> Response:
        organization = self.get_organization(pk)
        subscription = ensure_organization_subscription(organization)
        serializer = self.get_serializer(subscription)
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrganizationCurrentView(GenericAPIView):
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request) -> Response:
        organization = get_user_organization(request.user)
        if not organization:
            return Response({"error": "No organization found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = self.get_serializer(organization)
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrganizationMemberListView(OrganizationAccessMixin, ListAPIView):
    serializer_class = OrganizationMemberSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        organization = self.get_organization(self.kwargs["org_id"])
        return OrganizationMember.objects.filter(organization=organization).select_related(
            "user", "organization"
        )


class OrganizationMemberDetailView(OrganizationAccessMixin, GenericAPIView):
    permission_classes = [IsAuthenticated]

    def get_member(self, organization: Organization, member_id: UUID) -> OrganizationMember:
        return get_object_or_404(
            OrganizationMember.objects.select_related("user", "organization"),
            id=member_id,
            organization=organization,
        )

    def patch(self, request, org_id: UUID, member_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        serializer = OrganizationMemberRoleUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        member = self.get_member(organization, member_id)
        try:
            member = update_member_role(member, serializer.validated_data["role"])
        except TeamServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OrganizationMemberSerializer(member).data, status=status.HTTP_200_OK)

    def delete(self, request, org_id: UUID, member_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        member = self.get_member(organization, member_id)
        try:
            remove_member(member)
        except TeamServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"success": True, "message": "Team member removed successfully."},
            status=status.HTTP_200_OK,
        )


class OrganizationInvitationListCreateView(OrganizationAccessMixin, GenericAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, org_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        serializer = OrganizationInvitationSerializer(
            pending_invitations(organization).select_related("invited_by"),
            many=True,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, org_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        serializer = TeamInviteSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = invite_user_to_organization(
                organization=organization,
                email=serializer.validated_data["email"],
                role=serializer.validated_data["role"],
                invited_by=request.user,
            )
        except TeamServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        response_data = {
            "status": result.status,
            "member": OrganizationMemberSerializer(result.member).data if result.member else None,
            "invitation": (
                OrganizationInvitationSerializer(result.invitation).data if result.invitation else None
            ),
            "email_sent": result.email_sent,
            "message": (
                "Member added successfully."
                if result.status == "active"
                else "Invitation created. It will be accepted automatically after the invited user verifies their account."
            ),
        }
        return Response(response_data, status=status.HTTP_201_CREATED)


class OrganizationInvitationDetailView(OrganizationAccessMixin, GenericAPIView):
    permission_classes = [IsAuthenticated]

    def get_invitation(self, organization: Organization, invitation_id: UUID) -> OrganizationInvitation:
        return get_object_or_404(
            OrganizationInvitation,
            id=invitation_id,
            organization=organization,
            status=OrganizationInvitationStatusChoice.PENDING,
        )

    def delete(self, request, org_id: UUID, invitation_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        invitation = self.get_invitation(organization, invitation_id)
        try:
            cancel_invitation(invitation)
        except TeamServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"success": True, "message": "Invitation cancelled successfully."},
            status=status.HTTP_200_OK,
        )


class OrganizationInvitationResendView(OrganizationInvitationDetailView):
    def post(self, request, org_id: UUID, invitation_id: UUID) -> Response:
        organization = self.get_organization(org_id)
        if not can_manage_organization(request.user, organization):
            return manager_permission_error()

        invitation = self.get_invitation(organization, invitation_id)
        try:
            email_sent = resend_invitation(invitation)
        except TeamServiceError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "invitation": OrganizationInvitationSerializer(invitation).data,
                "email_sent": email_sent,
                "message": "Invitation resent." if email_sent else "Invitation extended, but the email could not be sent.",
            },
            status=status.HTTP_200_OK,
        )
