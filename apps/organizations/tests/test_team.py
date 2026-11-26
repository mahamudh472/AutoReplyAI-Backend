from datetime import timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from common.enums import OrganizationInvitationStatusChoice, OrganizationRoleChoice
from apps.organizations.models import (
    OrganizationInvitation,
    OrganizationMember,
    OrganizationSubscription,
)
from apps.organizations.services import get_user_organization

User = get_user_model()


class TeamManagementAPITests(APITestCase):
    def setUp(self):
        self.owner = self.create_user("owner@example.com", "Owner")
        self.admin = self.create_user("admin@example.com", "Admin")
        self.member = self.create_user("member@example.com", "Member")
        self.viewer = self.create_user("viewer@example.com", "Viewer")
        self.existing_user = self.create_user("existing@example.com", "Existing User")
        self.organization = get_user_organization(self.owner)
        OrganizationMember.objects.create(
            organization=self.organization,
            user=self.admin,
            role=OrganizationRoleChoice.ADMIN,
        )
        OrganizationMember.objects.create(
            organization=self.organization,
            user=self.member,
            role=OrganizationRoleChoice.MEMBER,
        )
        OrganizationMember.objects.create(
            organization=self.organization,
            user=self.viewer,
            role=OrganizationRoleChoice.VIEWER,
        )
        subscription = OrganizationSubscription.objects.get(organization=self.organization)
        subscription.max_team_members = 20
        subscription.save()
        self.client.force_authenticate(self.owner)

    def create_user(self, email: str, name: str, is_active: bool = True):
        return User.objects.create_user(
            email=email,
            password="password123",
            full_name=name,
            is_active=is_active,
        )

    def invitations_url(self) -> str:
        return reverse("organization_invitation_list_create", kwargs={"org_id": self.organization.id})

    def members_url(self) -> str:
        return reverse("organization_member_list", kwargs={"org_id": self.organization.id})

    def invite(self, email: str, role: str = "member"):
        return self.client.post(self.invitations_url(), {"email": email, "role": role}, format="json")

    def test_inviting_unknown_email_creates_pending_invitation(self):
        response = self.invite("new-user@example.com", "viewer")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "invited")
        self.assertEqual(response.data["invitation"]["email"], "new-user@example.com")
        self.assertEqual(response.data["invitation"]["role"], "viewer")
        self.assertEqual(response.data["invitation"]["status"], "invited")
        self.assertIsNone(response.data["member"])
        self.assertTrue(
            OrganizationInvitation.objects.filter(
                organization=self.organization,
                email="new-user@example.com",
                status=OrganizationInvitationStatusChoice.PENDING,
            ).exists()
        )

        list_response = self.client.get(self.invitations_url())
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_response.data), 1)

    def test_inviting_active_user_adds_membership_immediately(self):
        response = self.invite(self.existing_user.email, "admin")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "active")
        self.assertEqual(response.data["member"]["email"], self.existing_user.email)
        self.assertEqual(response.data["member"]["role"], "admin")
        self.assertIsNone(response.data["invitation"])
        self.assertTrue(
            OrganizationMember.objects.filter(
                organization=self.organization,
                user=self.existing_user,
                role=OrganizationRoleChoice.ADMIN,
            ).exists()
        )

        members_response = self.client.get(self.members_url())
        self.assertEqual(len(members_response.data), 5)

    def test_duplicate_member_and_invitation_are_rejected(self):
        response = self.invite(self.member.email)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already a member", response.data["error"])

        first_invite = self.invite("pending@example.com")
        self.assertEqual(first_invite.status_code, status.HTTP_201_CREATED)
        duplicate_invite = self.invite("PENDING@example.com")
        self.assertEqual(duplicate_invite.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already exists", duplicate_invite.data["error"])

    def test_owner_role_cannot_be_invited_or_assigned(self):
        response = self.invite("another-owner@example.com", "owner")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        member = OrganizationMember.objects.get(organization=self.organization, user=self.member)
        url = reverse(
            "organization_member_detail",
            kwargs={"org_id": self.organization.id, "member_id": member.id},
        )
        response = self.client.patch(url, {"role": "owner"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_can_manage_but_member_and_viewer_cannot(self):
        self.client.force_authenticate(self.admin)
        response = self.invite("admin-invite@example.com")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        for user in (self.member, self.viewer):
            self.client.force_authenticate(user)
            list_response = self.client.get(self.members_url())
            self.assertEqual(list_response.status_code, status.HTTP_200_OK)
            invite_response = self.invite(f"forbidden-{user.id}@example.com")
            self.assertEqual(invite_response.status_code, status.HTTP_403_FORBIDDEN)
            update_response = self.client.patch(
                reverse("organization_detail", kwargs={"pk": self.organization.id}),
                {"name": "Unauthorized rename"},
                format="json",
            )
            self.assertEqual(update_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_update_organization(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            reverse("organization_detail", kwargs={"pk": self.organization.id}),
            {"name": "Admin updated name"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.name, "Admin updated name")

    def test_member_role_update_removal_and_owner_protection(self):
        member = OrganizationMember.objects.get(organization=self.organization, user=self.member)
        owner_membership = OrganizationMember.objects.get(organization=self.organization, user=self.owner)
        member_url = reverse(
            "organization_member_detail",
            kwargs={"org_id": self.organization.id, "member_id": member.id},
        )
        owner_url = reverse(
            "organization_member_detail",
            kwargs={"org_id": self.organization.id, "member_id": owner_membership.id},
        )

        response = self.client.patch(member_url, {"role": "viewer"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["role"], "viewer")
        member.refresh_from_db()
        self.assertEqual(member.role, OrganizationRoleChoice.VIEWER)

        response = self.client.delete(owner_url)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(OrganizationMember.objects.filter(id=owner_membership.id).exists())

        response = self.client.delete(member_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(OrganizationMember.objects.filter(id=member.id).exists())

    def test_pending_invitation_is_accepted_when_user_becomes_active(self):
        invite_response = self.invite("future@example.com", "viewer")
        self.assertEqual(invite_response.status_code, status.HTTP_201_CREATED)

        future_user = self.create_user("future@example.com", "Future User", is_active=False)
        self.assertFalse(
            OrganizationMember.objects.filter(organization=self.organization, user=future_user).exists()
        )

        future_user.is_active = True
        future_user.save()

        membership = OrganizationMember.objects.get(organization=self.organization, user=future_user)
        self.assertEqual(membership.role, OrganizationRoleChoice.VIEWER)
        invitation = OrganizationInvitation.objects.get(
            organization=self.organization,
            email="future@example.com",
        )
        self.assertEqual(invitation.status, OrganizationInvitationStatusChoice.ACCEPTED)
        self.assertEqual(invitation.accepted_by, future_user)
        self.assertIsNotNone(invitation.accepted_at)

    def test_registration_does_not_accept_invitation_before_verification(self):
        self.invite("signup@example.com", "admin")
        self.client.force_authenticate(user=None)

        response = self.client.post(
            reverse("register"),
            {
                "email": "signup@example.com",
                "password": "StrongPass123!",
                "full_name": "Signup User",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        signup_user = User.objects.get(email="signup@example.com")
        self.assertFalse(signup_user.is_active)
        self.assertFalse(
            OrganizationMember.objects.filter(organization=self.organization, user=signup_user).exists()
        )

        signup_user.is_active = True
        signup_user.save()
        self.assertTrue(
            OrganizationMember.objects.filter(
                organization=self.organization,
                user=signup_user,
                role=OrganizationRoleChoice.ADMIN,
            ).exists()
        )

    def test_expired_invitation_is_not_accepted_and_can_be_replaced(self):
        self.invite("expired@example.com")
        invitation = OrganizationInvitation.objects.get(email="expired@example.com")
        invitation.expires_at = timezone.now() - timedelta(days=1)
        invitation.save()

        expired_user = self.create_user("expired@example.com", "Expired User", is_active=False)
        expired_user.is_active = True
        expired_user.save()
        self.assertFalse(
            OrganizationMember.objects.filter(organization=self.organization, user=expired_user).exists()
        )

        response = self.invite("expired@example.com", "admin")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], "active")
        self.assertTrue(
            OrganizationMember.objects.filter(
                organization=self.organization,
                user=expired_user,
                role=OrganizationRoleChoice.ADMIN,
            ).exists()
        )

    def test_seat_limit_counts_members_and_pending_invitations(self):
        subscription = OrganizationSubscription.objects.get(organization=self.organization)
        subscription.max_team_members = 5
        subscription.save()

        response = self.invite("last-seat@example.com")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        over_limit_response = self.invite("over-limit@example.com")
        self.assertEqual(over_limit_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("limit reached", over_limit_response.data["error"])

        usage_response = self.client.get(
            reverse("organization_subscription", kwargs={"pk": self.organization.id})
        )
        self.assertEqual(usage_response.data["features"]["used_team_members"], 5)
        self.assertEqual(usage_response.data["features"]["max_team_members"], 5)

    def test_cancel_and_resend_invitation(self):
        response = self.invite("cancel@example.com")
        invitation_id = response.data["invitation"]["id"]
        detail_url = reverse(
            "organization_invitation_detail",
            kwargs={"org_id": self.organization.id, "invitation_id": invitation_id},
        )
        resend_url = reverse(
            "organization_invitation_resend",
            kwargs={"org_id": self.organization.id, "invitation_id": invitation_id},
        )

        resend_response = self.client.post(resend_url)
        self.assertEqual(resend_response.status_code, status.HTTP_200_OK)
        self.assertIn("invitation", resend_response.data)

        cancel_response = self.client.delete(detail_url)
        self.assertEqual(cancel_response.status_code, status.HTTP_200_OK)
        self.assertFalse(OrganizationInvitation.objects.filter(id=invitation_id).exists())

    def test_onboarding_completion_is_persistent_profile_state(self):
        response = self.client.patch(
            reverse("profile_update"),
            {"onboarding_completed": True},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.onboarding_completed)

        profile_response = self.client.get(reverse("profile"))
        self.assertTrue(profile_response.data["onboarding_completed"])
