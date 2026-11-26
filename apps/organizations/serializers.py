import os
from typing import Optional

from rest_framework import serializers

from .models import (
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationSubscription,
)
from .services import get_team_seat_usage, validate_invitable_role


class OrganizationMemberSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    name = serializers.CharField(source="user.full_name", read_only=True)
    role = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    last_active = serializers.DateTimeField(source="user.last_login", read_only=True)

    class Meta:
        model = OrganizationMember
        fields = (
            "id",
            "organization",
            "user",
            "email",
            "name",
            "role",
            "status",
            "last_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_role(self, obj: OrganizationMember) -> str:
        return obj.role.lower()

    def get_status(self, obj: OrganizationMember) -> str:
        return "active"


class OrganizationInvitationSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    invited_by_name = serializers.CharField(source="invited_by.full_name", read_only=True)

    class Meta:
        model = OrganizationInvitation
        fields = (
            "id",
            "organization",
            "email",
            "role",
            "status",
            "invited_by",
            "invited_by_name",
            "expires_at",
            "created_at",
        )
        read_only_fields = fields

    def get_role(self, obj: OrganizationInvitation) -> str:
        return obj.role.lower()

    def get_status(self, obj: OrganizationInvitation) -> str:
        return "invited"


class TeamInviteSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.CharField(default="member")

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate_role(self, value: str) -> str:
        try:
            return validate_invitable_role(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class OrganizationMemberRoleUpdateSerializer(serializers.Serializer):
    role = serializers.CharField()

    def validate_role(self, value: str) -> str:
        try:
            return validate_invitable_role(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class OrganizationListSerializer(serializers.ModelSerializer):
    logo_url = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    members_count = serializers.IntegerField(source="members.count", read_only=True)

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "logo_url",
            "role",
            "members_count",
        )
        read_only_fields = fields

    def get_logo_url(self, obj: Organization) -> Optional[str]:
        if obj.logo:
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.logo.url)
            return obj.logo.url
        return None

    def get_role(self, obj: Organization) -> str:
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            if obj.owner_id == request.user.id:
                return "owner"
            membership = obj.members.filter(user=request.user).first()
            if membership:
                return membership.role.lower()
        return "member"


class OrganizationSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(source="owner.email", read_only=True)
    members_count = serializers.IntegerField(source="members.count", read_only=True)
    logo_url = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = (
            "id",
            "name",
            "slug",
            "logo_url",
            "default_language",
            "timezone",
            "description",
            "owner",
            "owner_email",
            "members_count",
            "created_at",
            "updated_at",
            "role",
        )
        read_only_fields = (
            "id",
            "owner",
            "owner_email",
            "members_count",
            "logo_url",
            "created_at",
            "updated_at",
            "role",
        )

    def get_logo_url(self, obj: Organization) -> Optional[str]:
        if obj.logo:
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.logo.url)
            return obj.logo.url
        return None

    def get_role(self, obj: Organization) -> str:
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            if obj.owner_id == request.user.id:
                return "owner"
            membership = obj.members.filter(user=request.user).first()
            if membership:
                return membership.role.lower()
        return "member"

    def validate_slug(self, value: str) -> str:
        if value:
            queryset = Organization.objects.filter(slug=value)
            if self.instance:
                queryset = queryset.exclude(id=self.instance.id)
            if queryset.exists():
                raise serializers.ValidationError("Organization with this slug already exists.")
        return value

    def validate_description(self, value: str) -> str:
        if value and len(value) > 500:
            raise serializers.ValidationError("Ensure this field has no more than 500 characters.")
        return value


class OrganizationLogoUploadSerializer(serializers.Serializer):
    logo = serializers.FileField(required=True)

    def validate_logo(self, value):
        valid_extensions = (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif")
        extension = os.path.splitext(value.name)[1].lower()
        if extension not in valid_extensions:
            raise serializers.ValidationError("Unsupported file format. Please upload PNG, JPG, SVG, or WEBP.")
        if value.size > 2 * 1024 * 1024:
            raise serializers.ValidationError("Logo file size cannot exceed 2MB.")
        return value


class OrganizationSubscriptionSerializer(serializers.ModelSerializer):
    features = serializers.SerializerMethodField()

    class Meta:
        model = OrganizationSubscription
        fields = (
            "plan_name",
            "status",
            "billing_cycle",
            "features",
            "renews_at",
        )
        read_only_fields = fields

    def get_features(self, obj: OrganizationSubscription):
        organization = obj.organization
        used_connected_accounts = organization.integrations.count() if hasattr(organization, "integrations") else 0

        from apps.integrations.models import MessageLog
        used_messages = MessageLog.objects.filter(integration__organization=organization).count()

        return {
            "max_messages": obj.max_messages,
            "used_messages": used_messages,
            "max_team_members": obj.max_team_members,
            "used_team_members": get_team_seat_usage(organization),
            "max_connected_accounts": obj.max_connected_accounts,
            "used_connected_accounts": used_connected_accounts,
        }
