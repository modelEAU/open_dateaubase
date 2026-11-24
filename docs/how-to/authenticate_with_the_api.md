# Authenticate with the API

The open_datEAUbase API uses bearer tokens. Most endpoints require authentication; only health checks, login and invite acceptance are public.

This guide shows how to obtain a token and use it in API requests.

## Get a token

```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.org", "password": "your_password"}'
```

The response contains an `access_token`:

```json
{"access_token": "eyJ...", "token_type": "bearer"}
```

The token is for your first organization; `POST /api/v1/auth/switch-org` with `{"org_id": ...}` reissues it for another one you belong to.

## Join an organization

Accounts are created from invites. An organization admin creates one with `POST /api/v1/auth/invites` (`{"role": "member"}`; also `admin` or `guest`) and passes you the `token` it returns. The invite works once and expires after 7 days:

```bash
curl -X POST http://localhost:8000/api/v1/auth/invites/accept \
  -H "Content-Type: application/json" \
  -d '{"token": "...", "email": "you@example.org", "first_name": "Your", "last_name": "Name", "password": "at-least-8-chars"}'
```

Leave out `first_name` and `last_name` if you already have an account; the password must then be that account's. Joining an organization links your login to a person in it: the organization's existing person with your e-mail address when there is exactly one and no other login holds it, otherwise a new person made from your names. A new install's first platform admin is created by the app's setup wizard (see the deployment guide). Platform admins create organizations with `POST /api/v1/orgs` (`{"name": ...}`), which returns the invite for the organization's first admin.

## Use the token

Include the token in the `Authorization` header for all protected requests:

```bash
curl http://localhost:8000/api/v1/campaigns \
  -H "Authorization: Bearer eyJ..."
```

## Service tokens for machine clients

For the importer or other unattended scripts, an organization admin creates a service token on the app's **Organization** page (or with `POST /api/v1/org/service-tokens`) and the client sends it as a bearer token, set as `API_SERVICE_TOKEN` for the importer. A token acts as a member of its organization only; revoke it from the same page.

## See also

- [API Reference](../reference/api/index.md) — interactive endpoint reference.
- [Ingest Sensor CSV](ingest_sensor_csv.md) — authenticated example.
