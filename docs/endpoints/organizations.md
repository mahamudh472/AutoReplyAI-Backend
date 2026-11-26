# Organizations Endpoints

Back to index: [ENDPOINT_LIST.md](../ENDPOINT_LIST.md)

## Endpoint Inventory

- GET `/api/v1/organizations/` — List all user organizations (for dropdown switcher)
- POST `/api/v1/organizations/` — Create a new organization
- GET `/api/v1/organizations/{id}/` — Retrieve organization details
- PATCH `/api/v1/organizations/{id}/` — Update organization settings
- POST `/api/v1/organizations/{id}/logo/` — Upload / change organization logo
- DELETE `/api/v1/organizations/{id}/logo/` — Remove organization logo
- DELETE `/api/v1/organizations/{id}/` — Permanently delete organization
- GET `/api/v1/organizations/{id}/subscription/` — Get subscription plan & usage summary
- GET `/api/v1/organizations/current/` — Get primary organization details
- GET `/api/v1/organizations/{org_id}/members/` — List active organization members
- PATCH `/api/v1/organizations/{org_id}/members/{member_id}/` — Change a member role
- DELETE `/api/v1/organizations/{org_id}/members/{member_id}/` — Remove a member
- GET `/api/v1/organizations/{org_id}/invitations/` — List pending invitations
- POST `/api/v1/organizations/{org_id}/invitations/` — Invite by email
- DELETE `/api/v1/organizations/{org_id}/invitations/{invitation_id}/` — Cancel an invitation
- POST `/api/v1/organizations/{org_id}/invitations/{invitation_id}/resend/` — Resend an invitation

---

## 1. GET /api/v1/organizations/

Description: List all organizations belonging to the authenticated user (for the organization switcher dropdown).

Auth: Required (Bearer access token)

Success response (200 OK):

```json
[
  {
    "id": "e4b3c2a1-0987-6543-21fe-dcba09876543",
    "name": "ABC Store",
    "slug": "abc-store",
    "logo_url": "http://localhost:8000/media/organization_logos/2026/08/logo.png",
    "role": "owner"
  },
  {
    "id": "2c5d9e1f-8a4b-7c3d-1234-567890abcdef",
    "name": "XYZ Agency",
    "slug": "xyz-agency",
    "logo_url": null,
    "role": "member"
  }
]
```

---

## 2. POST /api/v1/organizations/

Description: Create a new organization.

Auth: Required (Bearer access token)

Request JSON:

```json
{
  "name": "ABC Store",
  "slug": "abc-store",
  "default_language": "English",
  "timezone": "GMT+06:00",
  "description": "We sell high-quality products."
}
```

Success response (201 Created): Returns the created organization details.

---

## 3. GET /api/v1/organizations/{id}/

Description: Retrieve details of a specific organization.

Auth: Required (Bearer access token)

Success response (200 OK):

```json
{
  "id": "e4b3c2a1-0987-6543-21fe-dcba09876543",
  "name": "ABC Store",
  "slug": "abc-store",
  "logo_url": "http://localhost:8000/media/organization_logos/2026/08/logo.png",
  "default_language": "English",
  "timezone": "GMT+06:00",
  "description": "We sell high-quality products and provide excellent customer support.",
  "created_at": "2026-01-15T10:00:00Z",
  "updated_at": "2026-08-30T14:20:00Z",
  "role": "owner"
}
```

---

## 4. PATCH /api/v1/organizations/{id}/

Description: Update organization settings.

Auth: Required (Bearer access token)

Request JSON:

```json
{
  "name": "ABC Store",
  "slug": "abc-store",
  "default_language": "English",
  "timezone": "GMT+06:00",
  "description": "We sell high-quality products and provide excellent customer support."
}
```

Success response (200 OK): Returns the updated organization object with `updated_at`.

---

## 5. POST /api/v1/organizations/{id}/logo/

Description: Upload or change organization logo image (JPG, PNG, SVG ≤ 2MB).

Auth: Required (Bearer access token)

Content-Type: `multipart/form-data`

Form Fields:
- `logo`: Binary image file (image/png, image/jpeg, image/svg+xml, image/webp)

Success response (200 OK):

```json
{
  "success": true,
  "logo_url": "http://localhost:8000/media/organization_logos/2026/08/logo.png"
}
```

---

## 6. DELETE /api/v1/organizations/{id}/logo/

Description: Remove organization logo.

Auth: Required (Bearer access token)

Success response (200 OK):

```json
{
  "success": true,
  "message": "Logo removed successfully",
  "logo_url": null
}
```

---

## 7. GET /api/v1/organizations/{id}/subscription/

Description: Get current subscription plan & usage summary (for sidebar plan card).

Auth: Required (Bearer access token)

Success response (200 OK):

```json
{
  "plan_name": "Starter Plan",
  "status": "active",
  "billing_cycle": "monthly",
  "features": {
    "max_messages": 10000,
    "used_messages": 450,
    "max_team_members": 5,
    "used_team_members": 2,
    "max_connected_accounts": 1,
    "used_connected_accounts": 1
  },
  "renews_at": "2026-09-15T00:00:00Z"
}
```

---

## 8. DELETE /api/v1/organizations/{id}/

Description: Permanently delete the organization (owner only).

Auth: Required (Bearer access token)

Success response (200 OK):

```json
{
  "success": true,
  "message": "Organization has been permanently deleted."
}
```

---

## Team & Invitations

### Roles and permissions

- `owner`: full control; cannot be removed or reassigned through the team API.
- `admin`: can update organization settings, manage the logo, and manage members/invitations.
- `member`: can use conversations and read team data.
- `viewer`: read-only access.
- Only owners and admins can invite, remove, or change roles.
- `owner` cannot be submitted as an invitation or role update.
- Seats are consumed by active members plus unexpired pending invitations.

### GET /api/v1/organizations/{org_id}/members/

Auth: Required. Any organization member can list active members.

Response (200 OK):

```json
[
  {
    "id": "2d31...",
    "organization": "e4b3...",
    "user": "90a1...",
    "email": "owner@example.com",
    "name": "Owner Name",
    "role": "owner",
    "status": "active",
    "last_active": "2026-11-26T10:20:00Z",
    "created_at": "2026-11-20T09:00:00Z",
    "updated_at": "2026-11-20T09:00:00Z"
  }
]
```

### PATCH /api/v1/organizations/{org_id}/members/{member_id}/

Auth: Required (owner or admin).

Request JSON:

```json
{ "role": "viewer" }
```

Response (200 OK): updated member object. `owner` is rejected with `400`.

### DELETE /api/v1/organizations/{org_id}/members/{member_id}/

Auth: Required (owner or admin). The organization owner cannot be removed.

Response (200 OK):

```json
{ "success": true, "message": "Team member removed successfully." }
```

### GET /api/v1/organizations/{org_id}/invitations/

Auth: Required. Lists unexpired pending invitations.

```json
[
  {
    "id": "b14a...",
    "organization": "e4b3...",
    "email": "new-user@example.com",
    "role": "member",
    "status": "invited",
    "invited_by": "90a1...",
    "invited_by_name": "Owner Name",
    "expires_at": "2026-12-10T09:00:00Z",
    "created_at": "2026-11-26T09:00:00Z"
  }
]
```

### POST /api/v1/organizations/{org_id}/invitations/

Auth: Required (owner or admin).

Request JSON:

```json
{
  "email": "new-user@example.com",
  "role": "member"
}
```

Behavior:

- An already-active registered user is added immediately as a member.
- An unknown or inactive email creates a pending invitation that expires after 14 days.
- When an invited user verifies that email address, pending invitations are accepted automatically.
- Duplicate members, duplicate pending invitations, owner invites, and exhausted seat limits return `400`.

Response when an active user is added immediately (`201 Created`):

```json
{
  "status": "active",
  "member": { "id": "2d31...", "email": "existing@example.com", "role": "admin", "status": "active" },
  "invitation": null,
  "email_sent": true,
  "message": "Member added successfully."
}
```

Response when a new email is invited (`201 Created`):

```json
{
  "status": "invited",
  "member": null,
  "invitation": { "id": "b14a...", "email": "new-user@example.com", "role": "member", "status": "invited" },
  "email_sent": true,
  "message": "Invitation created. It will be accepted automatically after the invited user verifies their account."
}
```

If SMTP is unavailable the invitation is still stored and `email_sent` is `false`.

### DELETE /api/v1/organizations/{org_id}/invitations/{invitation_id}/

Auth: Required (owner or admin). Cancels and deletes a pending invitation.

### POST /api/v1/organizations/{org_id}/invitations/{invitation_id}/resend/

Auth: Required (owner or admin). Extends the invitation for another 14 days and sends the email again.

```json
{
  "invitation": { "id": "b14a...", "status": "invited" },
  "email_sent": true,
  "message": "Invitation resent."
}
```

### Onboarding state

The user profile response now includes `onboarding_completed`. `PATCH /api/v1/accounts/profile/update/` accepts it, so onboarding completion is stored server-side instead of relying only on browser storage.
