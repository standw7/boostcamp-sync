"""
Boostcamp Sync — syncs iOS Boostcamp lifting workouts to Strava.

Receives workout data via POST /api/sync (called by an iOS Shortcut),
creates a Strava "WeightTraining" activity, and handles OAuth token refresh.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dateutil import parser as dateutil_parser
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Configuration (env vars)
# ---------------------------------------------------------------------------
STRAVA_CLIENT_ID = os.getenv("STRAVA_CLIENT_ID", "")
STRAVA_CLIENT_SECRET = os.getenv("STRAVA_CLIENT_SECRET", "")
STRAVA_REFRESH_TOKEN = os.getenv("STRAVA_REFRESH_TOKEN", "")
API_KEY = os.getenv("API_KEY", "")

TOKEN_FILE = Path("/data/strava_token.json")

STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"
STRAVA_ACTIVITIES_URL = "https://www.strava.com/api/v3/activities"
STRAVA_AUTH_URL = "https://www.strava.com/oauth/authorize"
OAUTH_REDIRECT_URI = os.getenv("OAUTH_REDIRECT_URI", "http://100.66.216.93:8087/auth/callback")

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="Boostcamp Sync")


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class WorkoutPayload(BaseModel):
    duration: float  # seconds
    calories: float | None = None
    start_date: str | None = None  # ISO-8601; defaults to now if omitted
    description: str | None = None  # override auto-generated description


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------
def _load_cached_token() -> dict | None:
    """Load the cached Strava token from disk, if it exists."""
    if TOKEN_FILE.exists():
        try:
            data = json.loads(TOKEN_FILE.read_text())
            return data
        except (json.JSONDecodeError, OSError):
            return None
    return None


def _save_token(token_data: dict) -> None:
    """Persist the Strava token to disk."""
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token_data))


async def get_access_token() -> str:
    """
    Return a valid Strava access token.

    If a cached token exists and hasn't expired, return it directly.
    Otherwise, perform an OAuth refresh and cache the new token.
    """
    cached = _load_cached_token()
    if cached:
        expires_at = cached.get("expires_at", 0)
        # Consider the token valid if it won't expire in the next 60 seconds
        if time.time() < expires_at - 60:
            return cached["access_token"]

    # Refresh the token
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            STRAVA_TOKEN_URL,
            data={
                "client_id": STRAVA_CLIENT_ID,
                "client_secret": STRAVA_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": (
                    cached["refresh_token"] if cached and "refresh_token" in cached
                    else STRAVA_REFRESH_TOKEN
                ),
            },
        )

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Strava token refresh failed: {resp.status_code} — {resp.text}",
        )

    token_data = resp.json()
    _save_token(token_data)
    return token_data["access_token"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _time_of_day(dt: datetime) -> str:
    """Return 'Morning', 'Afternoon', or 'Evening' based on the hour."""
    hour = dt.hour
    if 5 <= hour <= 11:
        return "Morning"
    elif 12 <= hour <= 16:
        return "Afternoon"
    else:
        return "Evening"


def _build_activity_name(start_dt: datetime) -> str:
    """Generate a name like 'Lifting Session - Feb 23 Morning'."""
    month_day = f"{start_dt.strftime('%b')} {start_dt.day}"  # e.g. "Feb 23"
    tod = _time_of_day(start_dt)
    return f"Lifting Session - {month_day} {tod}"


def _build_description(calories: float, duration_seconds: float) -> str:
    """Generate description like 'Boostcamp workout — 320 cal, 45 min'."""
    minutes = round(duration_seconds / 60)
    cals = round(calories)
    return f"Boostcamp workout — {cals} cal, {minutes} min"


async def _check_duplicate(access_token: str, start_dt: datetime) -> bool:
    """
    Check if Strava already has an activity within 5 minutes of *start_dt*.
    Returns True if a duplicate exists.
    """
    # Query a window: 10 minutes before and after the start time
    after_epoch = int((start_dt - timedelta(minutes=10)).timestamp())
    before_epoch = int((start_dt + timedelta(minutes=10)).timestamp())

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            STRAVA_ACTIVITIES_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            params={"after": after_epoch, "before": before_epoch, "per_page": 50},
        )

    if resp.status_code != 200:
        # If we can't check, let the creation attempt proceed
        return False

    activities = resp.json()
    for activity in activities:
        act_start = dateutil_parser.isoparse(activity["start_date"])
        if abs((act_start - start_dt).total_seconds()) <= 300:  # 5 minutes
            return True

    return False


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/sync")
async def sync_workout(
    payload: WorkoutPayload,
    x_api_key: str = Header(...),
):
    # 1. Validate API key
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

    # 2. Parse the start date (default to now if not provided)
    if payload.start_date:
        try:
            start_dt = dateutil_parser.parse(payload.start_date)
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid start_date: {exc}")
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
    else:
        start_dt = datetime.now().astimezone()

    # 3. Get a valid Strava access token
    access_token = await get_access_token()

    # 4. Check for duplicates
    if await _check_duplicate(access_token, start_dt):
        return {
            "status": "skipped",
            "reason": "duplicate",
        }

    # 5. Build the activity payload
    activity_name = _build_activity_name(start_dt)
    elapsed_time = int(payload.duration)
    minutes = round(payload.duration / 60)

    if payload.description:
        description = payload.description
    elif payload.calories:
        description = f"Boostcamp workout — {int(payload.calories)} cal, {minutes} min"
    else:
        description = f"Boostcamp workout — {minutes} min"

    strava_payload = {
        "name": activity_name,
        "type": "WeightTraining",
        "sport_type": "WeightTraining",
        "start_date_local": start_dt.isoformat(),
        "elapsed_time": elapsed_time,
        "description": description,
    }
    if payload.calories:
        strava_payload["calories"] = int(payload.calories)

    # 6. Create the Strava activity
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            STRAVA_ACTIVITIES_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            data=strava_payload,
        )

    if resp.status_code == 409:
        return {"status": "skipped", "reason": "duplicate"}

    if resp.status_code not in (200, 201):
        raise HTTPException(
            status_code=502,
            detail=f"Strava activity creation failed: {resp.status_code} — {resp.text}",
        )

    activity = resp.json()
    return {
        "status": "created",
        "strava_id": activity.get("id"),
        "name": activity_name,
    }


# ---------------------------------------------------------------------------
# OAuth endpoints (one-time setup)
# ---------------------------------------------------------------------------
@app.get("/auth/start")
async def auth_start():
    """Redirect to Strava to authorize with activity:write scope."""
    params = {
        "client_id": STRAVA_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": OAUTH_REDIRECT_URI,
        "scope": "activity:write,activity:read_all",
        "approval_prompt": "auto",
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return RedirectResponse(f"{STRAVA_AUTH_URL}?{query}")


@app.get("/auth/callback")
async def auth_callback(code: str = "", error: str = ""):
    """Exchange the authorization code for tokens and save them."""
    if error:
        return HTMLResponse(f"<h1>Authorization failed</h1><p>{error}</p>", status_code=400)

    if not code:
        return HTMLResponse("<h1>Missing authorization code</h1>", status_code=400)

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            STRAVA_TOKEN_URL,
            data={
                "client_id": STRAVA_CLIENT_ID,
                "client_secret": STRAVA_CLIENT_SECRET,
                "code": code,
                "grant_type": "authorization_code",
            },
        )

    if resp.status_code != 200:
        return HTMLResponse(
            f"<h1>Token exchange failed</h1><pre>{resp.text}</pre>",
            status_code=502,
        )

    token_data = resp.json()
    _save_token(token_data)

    athlete = token_data.get("athlete", {})
    name = athlete.get("firstname", "Unknown")
    return HTMLResponse(
        f"<h1>Authorized!</h1>"
        f"<p>Connected as <b>{name}</b>. Token saved with write permissions.</p>"
        f"<p>You can close this page. The sync service is ready to use.</p>"
    )
